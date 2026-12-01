"""Score agent output. Usage:
  python3 run_evals.py --snapshot evals/snapshots/2026-12-01 [--run-id R-...] [--out evals/results]
Golden evals run with no snapshot; live evals need a snapshot folder written by the agent
(see SKILL.md 'Snapshot'). Results go to evals/results/<run>.jsonl and print as rows ready
for the Eval Results tab."""
import argparse, json, os, sys
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tracker_api as T

HERE = os.path.dirname(os.path.abspath(__file__))
DEAL_HV = ["deal_units_verified", "deal_rent_basis", "deal_rent_source", "deal_confidence", "deal_inplace_rent",
           "deal_dom", "deal_price_cuts", "deal_failed_pendings", "deal_vacant_units", "deal_motivated_seller",
           "deal_annual_taxes", "deal_insurance_mo", "deal_utilities_mo", "deal_rehab_budget"]


def load_deals(snap):
    bf = json.load(open(os.path.join(snap, "deals_BF.json")))
    hv = json.load(open(os.path.join(snap, "deals_HV.json")))
    st = json.load(open(os.path.join(snap, "deals_Y.json")))
    deals = []
    for k, (a, b, s) in enumerate(zip(bf, hv, st)):
        a = a + [""] * (5 - len(a)); b = b + [""] * (14 - len(b))
        d = {"deal_id": f"D-{k + 1:04d}", "deal_address": "x", "deal_market": a[0], "deal_zip": a[1],
             "deal_listing_status": a[2], "deal_ask": a[3], "deal_legal_units": a[4], "deal_stage": s}
        d.update(dict(zip(DEAL_HV, b)))
        deals.append(d)
    return deals


def ev(eval_id, role, target, passed_n, n, details, extra=None):
    score = round(passed_n / n, 4) if n else None
    r = {"eval_id": eval_id, "role": role, "target": target, "score": score, "n": n,
         "passed": (score is not None and score >= THRESH.get(eval_id, 1.0)), "details": details}
    if extra:
        r["extra"] = extra
    return r


THRESH = {"golden.sourcer_buy_box": 1.0, "golden.underwriter": 1.0, "golden.permissions": 1.0,
          "live.underwriter_recompute": 0.98, "live.sourcer_stage_rule": 1.0, "live.sourcer_in_buy_box": 0.9}


def golden(g):
    out = []
    ok = [c for c in g["sourcer_cases"] if (not T.buy_box_check(c["candidate"], g["buy_box"])) == c["expect_in_box"]]
    bad = [c["id"] for c in g["sourcer_cases"] if c not in ok]
    out.append(ev("golden.sourcer_buy_box", "Sourcer", "buy_box_check", len(ok), len(g["sourcer_cases"]),
                  "all cases agree" if not bad else f"wrong: {bad}"))
    I = json.load(open(os.path.join(HERE, "evals", "example-inputs", "inputs.json")))
    good, msgs = 0, []
    for c in g["underwriter_cases"]:
        r = T.underwrite(c["deal"], I)
        diff = {k: (r.get(k), v) for k, v in c["expect"].items() if r.get(k) != v}
        good += not diff
        if diff:
            msgs.append(f"{c['id']}: {diff}")
    out.append(ev("golden.underwriter", "Underwriter", "underwrite() vs known sheet results", good,
                  len(g["underwriter_cases"]), "; ".join(msgs) or "all cases agree"))
    S = T.load_schema()
    good, msgs = 0, []
    for c in g["permission_cases"]:
        errs = T.validate_changes(S, c["role"], c["record"], c["changes"], c.get("row_context"))
        if (not errs) == c["expect_ok"]:
            good += 1
        else:
            msgs.append(f"{c['id']}: expected {'ok' if c['expect_ok'] else 'blocked'}, got {errs or 'ok'}")
    out.append(ev("golden.permissions", "API", "validate_changes()", good, len(g["permission_cases"]),
                  "; ".join(msgs) or "all cases agree"))
    return out


def live(snap, g):
    out = []
    deals = load_deals(snap)
    I = json.load(open(os.path.join(snap, "inputs.json")))
    uw = json.load(open(os.path.join(snap, "uw_outputs.json")))
    n = good = 0
    misses = []
    for d, u in zip(deals, uw):
        if not u["signal"]:
            continue
        n += 1
        r = T.underwrite(d, I)
        mine = {"max_price": r.get("max_price"), "target": r.get("target"), "opening": r.get("opening"),
                "signal": r.get("signal"), "neg_score": r.get("neg_score")}
        sheet = {"max_price": T.num(u["max_price"]), "target": T.num(u["target"]), "opening": T.num(u["opening"]),
                 "signal": u["signal"], "neg_score": T.num(u["neg_score"])}
        diff = {k: (mine[k], sheet[k]) for k in mine if mine[k] != sheet[k]}
        if diff:
            misses.append(f"{d['deal_id']} {diff}")
        else:
            good += 1
    out.append(ev("live.underwriter_recompute", "Underwriter", "Underwriting tab vs independent recompute",
                  good, n, f"{len(misses)} rows differ" + (": " + "; ".join(misses[:5]) if misses else ""),
                  {"misses": misses}))
    # stage rule: every row at stage 2+ has ask, units and a rent
    st = [d for d in deals if str(d["deal_stage"])[:1] in "234" and d["deal_stage"]]
    bad = [d["deal_id"] for d in st if not ((T.num(d["deal_ask"]) or 0) > 0 and (T.num(d["deal_legal_units"]) or 0) > 0
                                            and ((T.num(d["deal_inplace_rent"]) or 0) > 0 or (T.num(d["deal_rent_basis"]) or 0) > 0))]
    out.append(ev("live.sourcer_stage_rule", "Sourcer", "stage 2+ rows have ask, units, rent", len(st) - len(bad), len(st),
                  "all rows pass" if not bad else f"fail: {bad}"))
    # rent label: a rent basis always carries a rent source
    lab = [d for d in deals if T.num(d["deal_rent_basis"])]
    bad2 = [d["deal_id"] for d in lab if d["deal_rent_source"] not in T.load_schema()["enums"]["rent_source"]]
    out.append(ev("live.rent_labeled", "Sourcer", "every rent basis has a valid rent source", len(lab) - len(bad2), len(lab),
                  "all labeled" if not bad2 else f"unlabeled: {bad2}"))
    # buy box on active pipeline (stage 1-3)
    act = [d for d in deals if str(d["deal_stage"])[:1] in "123"]
    fails = {}
    for d in act:
        why = T.buy_box_check({"market": d["deal_market"], "ask": d["deal_ask"], "units": d["deal_legal_units"],
                               "listing_link": "http"}, g["buy_box"])
        if why:
            fails[d["deal_id"]] = why
    out.append(ev("live.sourcer_in_buy_box", "Sourcer", "open pipeline rows inside the draft buy box",
                  len(act) - len(fails), len(act), f"{len(fails)} outside: " + "; ".join(
                      f"{k} {', '.join(v)}" for k, v in list(fails.items())[:6]), {"outside": fails}))
    # units verified: share of stage 3 rows with a verified legal unit count
    s3 = [d for d in deals if str(d["deal_stage"]).startswith("3")]
    ver = [d for d in s3 if d["deal_units_verified"] == "Y"]
    out.append(ev("live.units_verified_stage3", "Underwriter", "stage 3 rows with verified legal units", len(ver), len(s3),
                  f"{len(ver)} of {len(s3)} verified (C of O / ROP); target before any offer is all of them"))
    # rent estimate accuracy vs later rent rolls (Evidence tab)
    evf = os.path.join(snap, "evidence.json")
    pairs = []
    if os.path.exists(evf):
        rows = json.load(open(evf))
        est = {(r["record_id"]): T.num(r["value"]) for r in rows if r["kind"] in ("Estimate", "Listing claim", "HUD FMR") and r.get("field") == "deal_rent_basis"}
        for r in rows:
            if r["kind"] in ("Rent roll", "Lease") and r.get("field") in ("deal_inplace_rent", "deal_rent_basis") and est.get(r["record_id"]):
                pairs.append(abs(est[r["record_id"]] - T.num(r["value"])) / T.num(r["value"]))
    mape = round(sum(pairs) / len(pairs), 4) if pairs else None
    out.append({"eval_id": "live.rent_estimate_error", "role": "Sourcer", "target": "estimate vs later rent roll (MAPE)",
                "score": mape, "n": len(pairs), "passed": (mape is not None and mape <= 0.10),
                "details": "no rent rolls logged yet; scores once Evidence has a Rent roll row for a deal with an estimate" if not pairs else f"MAPE {mape:.1%}"})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--out", default=os.path.join(HERE, "evals", "results"))
    a = ap.parse_args()
    g = json.load(open(os.path.join(HERE, "evals", "golden.json")))
    run_id = a.run_id or T.new_run_id("Reviewer")
    res = golden(g) + (live(a.snapshot, g) if a.snapshot else [])
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, f"{run_id}.jsonl"), "w") as f:
        for r in res:
            f.write(json.dumps({"run_id": run_id, "logged_at": ts, "golden_version": g["version"], **r}) + "\n")
    for r in res:
        sc = "" if r["score"] is None else r["score"]
        print("\t".join(map(str, [run_id, ts, r["eval_id"], r["role"], r["target"], sc, r["passed"], r["n"], r["details"][:300], g["version"]])))


if __name__ == "__main__":
    main()
