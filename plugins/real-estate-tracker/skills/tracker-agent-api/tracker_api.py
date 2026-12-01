"""tracker_api: the contract agents use to read and write the two real-estate trackers.

The sheets stay the database; agents still read and write them through the Google Sheets
connector. This module is the part that must be deterministic:
  * schema + permissions  -> validate_changes()
  * stable IDs            -> next_id()
  * run log               -> new_run_id(), run_log_rows()
  * integrity             -> check_join()
  * independent math      -> underwrite()   (re-implements the Underwriting tab formulas)
  * buy box               -> buy_box_check()
No network calls, standard library only.
"""
from __future__ import annotations
import json, math, os, re
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))


def load_schema(path: str | None = None) -> dict:
    return json.load(open(path or os.path.join(HERE, "schema.json")))


# ---------- small helpers ----------
def col_to_idx(col: str) -> int:
    n = 0
    for ch in col.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def idx_to_col(i: int) -> str:
    s, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def num(v):
    """Sheet display value -> float or None ('$1,234' -> 1234.0, '12%' -> 0.12, '' -> None)."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("$", "").replace(",", "")
    if s == "":
        return None
    try:
        return float(s[:-1]) / 100 if s.endswith("%") else float(s)
    except ValueError:
        return None


def sheets_round(x: float, digits: int = 0) -> float:
    """Google Sheets ROUND: half away from zero (Python's round() is banker's)."""
    m = 10 ** digits
    return math.copysign(math.floor(abs(x) * m + 0.5), x) / m


def rounddown(x: float) -> float:
    return math.trunc(x)


# ---------- IDs ----------
def next_id(existing: list[str], prefix: str, width: int) -> str:
    pat = re.compile(rf"^{re.escape(prefix)}(\d{{{width}}})$")
    nums = [int(m.group(1)) for e in existing if e and (m := pat.match(str(e)))]
    return f"{prefix}{(max(nums) + 1 if nums else 1):0{width}d}"


def new_run_id(role: str, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return f"R-{now.strftime('%Y%m%dT%H%M%SZ')}-{role.lower()}"


# ---------- schema lookups ----------
def field_spec(schema: dict, record: str, key: str) -> dict | None:
    for f in schema["records"][record]["fields"]:
        if f["key"] == key:
            return f
    return None


STAGE_RANK = {"1": 1, "2": 2, "3": 3, "4": 4}


def validate_changes(schema: dict, role: str, record: str, changes: list[dict], row_context: dict | None = None,
                     new_row: bool = False) -> list[str]:
    """changes: [{record_id, field, before, after}]. Returns a list of problems (empty = OK).
    row_context: current values of the row by field key (for the stage rule)."""
    errs = []
    rec = schema["records"].get(record)
    if rec is None:
        return [f"unknown record {record}"]
    if rec.get("read_only"):
        return [f"{record} is formula output; agents never write it"]
    for ch in changes:
        f = field_spec(schema, record, ch["field"])
        where = f"{ch.get('record_id')}.{ch['field']}"
        if f is None:
            errs.append(f"{where}: unknown field")
            continue
        if f["formula"]:
            errs.append(f"{where}: formula column, never type over")
            continue
        writers = [w.rstrip("*") for w in f["writers"]]
        if role != "Owner" and role not in writers and "(API)" not in writers and not (
                role == "Lead" and record == "task"):
            # Sourcer may fill any sourcing column on a NEW deal row
            if not (new_row and role == "Sourcer" and record == "deal"
                    and f["key"] not in ("deal_units_verified", "deal_inplace_rent", "deal_tax_stress_override")):
                errs.append(f"{where}: role {role} may not write this field (writers: {', '.join(f['writers'])})")
        if f["key"] == rec["id_field"] and ch.get("before") not in (None, "") and ch["before"] != ch["after"]:
            errs.append(f"{where}: IDs are permanent; never edit or reuse one")
        after = ch.get("after")
        if f["enum"] and after not in (None, ""):
            allowed = schema["enums"][f["enum"]]
            if after not in allowed:
                errs.append(f"{where}: '{after}' not in {f['enum']} {allowed}")
        if f["type"] in ("money", "int", "number", "pct") and after not in (None, "") and num(after) is None:
            errs.append(f"{where}: '{after}' is not a number")
        if f["type"] == "url" and after not in (None, "") and not str(after).startswith("http"):
            errs.append(f"{where}: not a URL")
        if f["type"] == "id" and f["key"] == rec["id_field"] and after:
            pfx, w = rec.get("id_prefix"), rec.get("id_width")
            if pfx and not re.fullmatch(rf"{re.escape(pfx)}\d{{{w}}}", str(after)):
                errs.append(f"{where}: ID must look like {pfx}{'0'*w}")
        # Sourcer stage rule (owner, 11/30/26): only 1 -> 2, and only with ask, units and a rent
        if record == "deal" and f["key"] == "deal_stage" and role == "Sourcer":
            b, a = str(ch.get("before") or "")[:1], str(after or "")[:1]
            ctx = row_context or {}
            rent = num(ctx.get("deal_inplace_rent")) or num(ctx.get("deal_rent_basis"))
            if not (b in ("", "1") and a in ("1", "2")):
                errs.append(f"{where}: Sourcer may only set stage 1 or move 1 -> 2")
            elif a == "2" and not ((num(ctx.get("deal_ask")) or 0) > 0 and (num(ctx.get("deal_legal_units")) or 0) > 0
                                   and (rent or 0) > 0):
                errs.append(f"{where}: 1 -> 2 needs ask > 0, legal units > 0 and a rent > 0")
        if record == "deal" and f["key"] == "deal_stage" and role not in ("Lead", "Owner", "Sourcer"):
            errs.append(f"{where}: only Lead/Owner move stages")
    return errs


def run_log_rows(run_id: str, role: str, session: str, tracker: str, tab: str, changes: list[dict],
                 source: str, reason: str, approval_ref: str = "", action: str = "update",
                 now: datetime | None = None) -> list[list[str]]:
    """One Run Log row per changed cell, in the Run Log column order."""
    ts = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M:%SZ")
    rows = []
    for ch in changes:
        before = "" if ch.get("before") is None else str(ch["before"])
        after = "" if ch.get("after") is None else str(ch["after"])
        undo = ch.get("undo") or (f"Set {ch['field']} on {ch.get('record_id')} back to "
                                  f"{before!r}" if before else f"Clear {ch['field']} on {ch.get('record_id')}")
        rows.append([run_id, ts, role, session, tracker, tab, ch.get("record_id", ""), ch["field"],
                     ch.get("action", action), before, after, source, reason, approval_ref, undo])
    return rows


# ---------- integrity ----------
def check_join(deal_ids: list[str], deal_addrs: list[str], uw_ids: list[str], uw_addrs: list[str]) -> list[str]:
    """Underwriting row k must read Deals row k. Returns mismatches."""
    out = []
    for k in range(max(len(deal_ids), len(uw_ids))):
        di = deal_ids[k] if k < len(deal_ids) else ""
        ui = uw_ids[k] if k < len(uw_ids) else ""
        da = deal_addrs[k] if k < len(deal_addrs) else ""
        ua = uw_addrs[k] if k < len(uw_addrs) else ""
        if di != ui or da != ua:
            out.append(f"row {k + 4}: Deals {di} {da!r} vs Underwriting {ui} {ua!r}")
    ids = [d for d in deal_ids if d]
    dup = {d for d in ids if ids.count(d) > 1}
    if dup:
        out.append(f"duplicate Deal IDs: {sorted(dup)}")
    return out


# ---------- independent underwriting (mirrors Underwriting!A4:AG4, 12/1/26) ----------
def underwrite(d: dict, I: dict) -> dict:
    """d: deal fields by key (display values OK). I: Inputs snapshot. Returns the main outputs."""
    ask, F, L, Iv = num(d.get("deal_ask")), num(d.get("deal_legal_units")), num(d.get("deal_inplace_rent")), num(d.get("deal_rent_basis"))
    stage = str(d.get("deal_stage") or "")
    if not d.get("deal_address", "x") or stage == "" or stage.startswith("1"):
        return {"data_check": ""}
    rent0 = Iv if (L in (None, 0)) else L
    if not (ask and F and rent0 and ask > 0 and F > 0 and rent0 > 0):
        return {"data_check": "NEEDS DATA", "signal": "NEEDS DATA"}
    P = num(d.get("deal_vacant_units"))
    R, S, T, U = (num(d.get(k)) or 0 for k in ("deal_annual_taxes", "deal_insurance_mo", "deal_utilities_mo", "deal_rehab_budget"))
    Lz = L or 0
    if L in (None, 0):
        B = Iv
    elif (P or 0) > 0 and (Iv or 0) > 0:
        B = min(max(Lz, Iv), Lz + P * Iv / F)
    else:
        B = Lz
    C = R / 12 + max(S, I["InsMinPU"] * F) + T
    D = U + I["LeaseUp"] * (P or 0) * B / F + I["ResMo"] * (C - T)
    Z = I["LoanCoeff5"] if F >= 5 else I["LoanCoeff"]
    AA = I["LoanCoeffDS5"] if F >= 5 else I["LoanCoeffDS"]
    zip_ = str(d.get("deal_zip") or "")
    AB = I["ClosingPhilly"] if zip_[:3] == "191" else I["ClosingPct"]
    AC = B * I["BaseFactor"] - C - F * (I["RepairsPU"] + I["CapExPU"])
    AD = B * I["DSFactor"] - C - F * (I["RepairsPU"] + I["CapExPU"])
    coc = I["CoCTarget"] / 12
    lim = {
        "Cash flow": max(0, (AC - I["CFPerUnit"] * F) / Z),
        "Downside CF": max(0, AD / AA),
        "DSCR": max(0, (B / I["DSCRMin"] - (C - T)) / Z),
        "Cash-on-cash": max(0, (AC - coc * D) / (Z + coc * (I["DownPct"] + AB + I["ResMo"] * Z))),
        "Cash budget": max(0, (I["CashBudget"] - D) / (I["DownPct"] + AB + I["ResMo"] * Z)),
    }
    mn = min(lim.values())
    J = rounddown(mn / 1000) * 1000
    K = next(k for k, v in lim.items() if v == mn)
    Lt = min(ask, rounddown(J * I["TgtOfMax"] / 1000) * 1000)
    M_, N_, O_, Q_ = (d.get(k) for k in ("deal_dom", "deal_price_cuts", "deal_failed_pendings", "deal_motivated_seller"))
    blank = lambda v: v in (None, "")
    if blank(M_) and blank(N_) and blank(O_) and blank(d.get("deal_vacant_units")) and Q_ != "Y":
        Mscore = None
    else:
        s = (0 if blank(M_) else 35 * min(num(M_) / 90, 1)) + (0 if blank(N_) else 25 * min(num(N_) / ask / 0.1, 1)) \
            + (0 if blank(O_) else 20 * min(num(O_), 2) / 2) + (0 if blank(d.get("deal_vacant_units")) else 10 * min(P / F, 1)) \
            + (10 if Q_ == "Y" else 0)
        Mscore = sheets_round(s)
    Nopen = min(ask, rounddown(Lt * (1 - (I["OpenMin"] + I["OpenExtra"] * (Mscore or 0) / 100)) / 1000) * 1000)
    O = AC - Z * Lt
    Ucut = max(0, 1 - J / ask)
    Vreal = None if Mscore is None else 0.03 + 0.12 * Mscore / 100
    ppu = (I.get("PPUTable") or {}).get(zip_[:3])
    try:
        AE = min(100, sheets_round((max(0, min(100, 50 + 250 * (ppu - ask / F) / ppu))
                                    + max(0, min(100, 50 + 50 * (I["TargetGRM"] - ask / (B * 12))))) / 2))
    except (TypeError, ZeroDivisionError):
        AE = None
    hv = str(d.get("deal_units_verified") or "").lower()
    if hv in ("not legal", "fail", "failed"):
        W = "PASS - legal units"
    elif Ucut > I["StretchMax"]:
        W = "PASS"
    elif J >= ask:
        mom = (I.get("MomentumPass") or {}).get(zip_)
        W = "WORKS AT ASK - weak value" if (mom is not True or (AE is not None and AE < I["MinValue"])) else "GOOD DEAL"
    elif Vreal is not None and Ucut <= Vreal:
        W = "NEGOTIATE"
    else:
        W = "STRETCH"
    return {"data_check": "OK", "rent": B, "fixed_costs": C, "cash_reserve_items": D, "limits": lim, "max_price": J,
            "binding_limit": K, "target": Lt, "neg_score": Mscore, "opening": Nopen, "cf_mo": O,
            "value_score": AE, "signal": W}


# ---------- buy box ----------
def buy_box_check(c: dict, box: dict) -> list[str]:
    """c: candidate listing (market, ask, units, units_verified, listing_link, rent_source).
    Returns reasons it fails the buy box (empty = in the box)."""
    why = []
    ask, units = num(c.get("ask")), num(c.get("units"))
    if c.get("market") not in box["markets"]:
        why.append(f"market {c.get('market')!r} not in buy box")
    if ask is None:
        why.append("no ask")
    elif not (box["ask_min"] <= ask <= box["ask_max"]):
        why.append(f"ask {ask:,.0f} outside {box['ask_min']:,}-{box['ask_max']:,}")
    if units is None:
        why.append("unit count not stated")
    elif not (box["units_min"] <= units <= box["units_max"]):
        why.append(f"{units:.0f} units outside {box['units_min']}-{box['units_max']}")
    if not str(c.get("listing_link") or "").startswith("http"):
        why.append("no direct listing link")
    return why
