"""Builds schema.json, the single source of truth for the tracker agent API.
Run: python3 build_schema.py   (then re-sync the Schema tab from schema.json)."""
import json
import os

MF = os.environ.get("MF_TRACKER_ID", "<multifamily-tracker-spreadsheet-id>")
AU = os.environ.get("AUCTION_TRACKER_ID", "<auction-tracker-spreadsheet-id>")

ENUMS = {
    "stage": ["1 - Sourced", "2 - Evaluated (In Underwriting)", "3 - Finalized (On Dashboard)", "4 - Pass / Archived"],
    "listing_status": ["Active", "Contingent", "Pending", "Off Market", "Sold", "Unknown"],
    "rent_source": ["Verified lease", "Rent roll", "Tax bill", "Listing claim", "Broker claim", "Comp", "Estimate"],
    "units_verified": ["Y", "N", "Not legal"],
    "area_risk": ["Low", "Medium", "High", "Unknown"],
    "confidence": ["High", "Medium", "Low"],
    "role": ["Lead", "Sourcer", "Underwriter", "Reviewer", "Outreach", "Lender", "Auction", "Owner"],
    "task_status": ["Queued", "In progress", "Needs review", "Reviewed - PASS", "Reviewed - FIX", "Awaiting owner", "Done", "Blocked"],
    "reviewer_verdict": ["PASS", "FIX"],
    "owner_approval": ["Not needed", "Pending", "Approved", "Edited", "Skipped"],
    "signal": ["GOOD DEAL", "WORKS AT ASK - weak value", "NEGOTIATE", "STRETCH", "PASS", "PASS - legal units", "NEEDS DATA"],
    "sale_status": ["Scheduled", "Postponed", "Adjourned", "Cancelled", "Sold", "Third-party sale", "Unknown"],
    "amount_kind": ["upset", "judgment", "announced at sale", "court-found debt", "none published"],
    "screen_verdict": ["Unscreened", "Screen out", "Watch", "Diligence", "Bid candidate"],
    "evidence_kind": ["Rent roll", "Lease", "Listing claim", "Broker claim", "Estimate", "HUD FMR", "Comp", "Tax bill",
                      "C of O / ROP", "Rehab estimate", "Inspection", "Photo review", "Other"],
    "run_action": ["create", "update", "clear", "stage", "note", "eval", "schema"],
}

R = {"lead": "Lead", "src": "Sourcer", "uw": "Underwriter", "rev": "Reviewer", "out": "Outreach",
     "lend": "Lender", "auc": "Auction", "own": "Owner"}

def f(col, key, typ, writers, enum=None, note="", named=True, formula=False, required=False):
    return {"col": col, "key": key, "type": typ, "writers": writers, "enum": enum, "note": note,
            "named_range": key if named else None, "formula": formula, "required": required}

deal_fields = [
    f("A", "deal_address", "text", ["Sourcer", "Lead"], required=True, note="Full street address; unique"),
    f("B", "deal_market", "text", ["Sourcer"], note="City, ST"),
    f("C", "deal_zip", "text", ["Sourcer"], note="Store as text (keeps leading 0)"),
    f("D", "deal_listing_status", "enum", ["Sourcer"], "listing_status", "Key only; detail goes in deal_status_notes"),
    f("E", "deal_ask", "money", ["Sourcer"], note="Current ask from the live listing"),
    f("F", "deal_legal_units", "int", ["Sourcer"]),
    f("G", "deal_unit_mix", "text", ["Sourcer"]),
    f("H", "deal_units_verified", "enum", ["Underwriter"], "units_verified", "Y only from a logged C of O / ROP document"),
    f("I", "deal_rent_basis", "money", ["Sourcer"], note="$/mo, labeled by deal_rent_source"),
    f("J", "deal_rent_source", "enum", ["Sourcer", "Underwriter"], "rent_source", "Underwriter may raise to Rent roll/Verified lease only from a logged document"),
    f("K", "deal_confidence", "enum", [], "confidence", "Formula; never type over", formula=True),
    f("L", "deal_inplace_rent", "money", ["Underwriter"], note="$/mo, from logged documents only"),
    f("M", "deal_dom", "int", ["Sourcer"]),
    f("N", "deal_price_cuts", "money", ["Sourcer"]),
    f("O", "deal_failed_pendings", "int", ["Sourcer"]),
    f("P", "deal_vacant_units", "int", ["Sourcer"]),
    f("Q", "deal_motivated_seller", "enum", ["Sourcer"], None, "Y only with a direct seller/agent statement"),
    f("R", "deal_annual_taxes", "money", ["Sourcer", "Underwriter"]),
    f("S", "deal_insurance_mo", "money", ["Sourcer"]),
    f("T", "deal_utilities_mo", "money", ["Sourcer"]),
    f("U", "deal_rehab_budget", "money", ["Sourcer", "Underwriter"], note="Estimate, not a bid; log an Evidence row with method"),
    f("V", "deal_tax_stress_override", "pct", ["Owner"]),
    f("W", "deal_listing_link", "url", ["Sourcer"], note="Direct listing page, not a search page"),
    f("X", "deal_notes", "text", ["Sourcer", "Underwriter", "Lead"], note="Append dated sentences; never rewrite others'"),
    f("Y", "deal_stage", "enum", ["Lead", "Sourcer*"], "stage", "*Sourcer: only 1 -> 2 when ask>0, units>0, rent>0 (owner rule 11/30/26)"),
    f("Z", "deal_area_risk", "enum", ["Sourcer"], "area_risk"),
    f("AA", "deal_status_notes", "text", ["Sourcer"]),
    f("AB", "deal_id", "id", ["Sourcer", "Lead"], None, "D-0001...; assigned once by the API (next_id); never reused or edited", required=True),
    f("AC", "deal_last_run_id", "id", ["(API)"], None, "Set by the API to the run that last wrote this row"),
]

uw_fields = [
    f("A", "uw_address", "text", [], formula=True), f("B", "uw_rent", "money", [], formula=True),
    f("J", "uw_max_price", "money", [], formula=True), f("K", "uw_binding_limit", "text", [], formula=True),
    f("L", "uw_target", "money", [], formula=True), f("M", "uw_negotiation_score", "int", [], formula=True),
    f("N", "uw_opening_offer", "money", [], formula=True), f("O", "uw_cf_mo", "money", [], formula=True),
    f("Q", "uw_dscr", "ratio", [], formula=True), f("R", "uw_coc", "pct", [], formula=True),
    f("S", "uw_cash_in", "money", [], formula=True), f("W", "uw_signal", "enum", [], "signal", formula=True),
    f("X", "uw_confidence", "enum", [], "confidence", formula=True), f("Y", "uw_next_action", "text", [], formula=True),
    f("AF", "uw_data_check", "text", [], formula=True), f("AG", "uw_status", "text", [], formula=True),
    f("AH", "uw_deal_id", "id", [], formula=True, note="Join key; must equal Deals AB on the same row"),
]

outreach_fields = [
    f("A", "out_date_sent", "datetime", ["Outreach"], named=False), f("B", "out_address", "text", ["Outreach"], named=False),
    f("G", "out_status", "text", ["Outreach"], named=False), f("H", "out_reply", "text", ["Outreach"], named=False),
    f("K", "out_cofo", "text", ["Outreach", "Underwriter"], named=False), f("L", "out_rent_roll", "text", ["Outreach", "Underwriter"], named=False),
    f("M", "out_follow_up_due", "date", ["Outreach"], named=False),
    f("O", "out_id", "id", ["Outreach", "Lead"], note="O-0001..."), f("P", "out_deal_id", "id", ["Outreach", "Lead"], note="Deal ID, blank if not on Deals"),
    f("Q", "out_last_run_id", "id", ["(API)"], named=False),
]

task_fields = [
    f("A", "task_id", "id", ["Lead"], note="T-001..."), f("C", "task_deal", "text", ["Lead"], named=False),
    f("D", "task_kind", "text", ["Lead"], named=False), f("E", "task_agent", "enum", ["Lead"], "role", named=False),
    f("F", "task_status", "enum", ["Lead", "(assigned agent)"], "task_status"),
    f("G", "task_claimed_at", "datetime", ["(assigned agent)"], named=False),
    f("I", "task_result", "text", ["(assigned agent)"], named=False),
    f("J", "task_verdict", "text", ["Reviewer"], "reviewer_verdict", "Starts with PASS or FIX", named=False),
    f("K", "task_owner_approval", "enum", ["Owner"], "owner_approval", "Decision record: only the owner writes K/L"),
    f("L", "task_decided_on", "date", ["Owner"], named=False),
]

evidence_fields = [
    f("A", "ev_id", "id", ["Sourcer", "Underwriter", "Outreach", "Auction"], note="E-0001..."),
    f("B", "ev_logged_at", "datetime", ["(API)"], named=False),
    f("C", "ev_record_id", "id", ["Sourcer", "Underwriter", "Outreach", "Auction"], note="D-xxxx or S-xxxx"),
    f("D", "ev_kind", "enum", ["Sourcer", "Underwriter", "Outreach", "Auction"], "evidence_kind"),
    f("E", "ev_field", "text", ["Sourcer", "Underwriter"], named=False, note="Field key it supports, e.g. deal_inplace_rent"),
    f("F", "ev_unit", "text", ["Sourcer", "Underwriter"], named=False, note="Unit label or 'building'"),
    f("G", "ev_value", "number", ["Sourcer", "Underwriter"], named=False),
    f("H", "ev_as_of", "date", ["Sourcer", "Underwriter"], named=False),
    f("I", "ev_source", "text", ["Sourcer", "Underwriter", "Outreach", "Auction"], named=False, note="Where it came from (doc name, listing, data set)"),
    f("J", "ev_method", "text", ["Sourcer", "Underwriter"], named=False),
    f("K", "ev_run_id", "id", ["(API)"], named=False),
    f("L", "ev_notes", "text", ["Sourcer", "Underwriter", "Reviewer"], named=False),
]

sale_fields = [
    f("A", "sale_id", "id", ["Auction*"], note="S-0001..."), f("B", "sale_date", "date", ["Auction*"]),
    f("D", "sale_state", "enum", ["Auction*"], None, "NJ / NY / CT / PA"), f("G", "sale_address", "text", ["Auction*"]),
    f("I", "sale_amount", "money", ["Auction*"]), f("J", "sale_amount_kind", "enum", ["Auction*"], "amount_kind"),
    f("K", "sale_status", "enum", ["Auction*"], "sale_status"),
    f("L", "sale_plaintiff", "text", ["Auction*"], named=False), f("M", "sale_docket", "text", ["Auction*"], named=False),
    f("N", "sale_source", "url", ["Auction*"], named=False),
    f("O", "sale_what_to_verify", "text", ["Auction*"], named=False),
    f("P", "sale_status_notes", "text", ["Auction*"], note="Detail that used to ride in Status (postponements, listed unit type)"),
    f("Q", "sale_units_verified", "int", ["Auction*"], note="Only from a C of O / tax record; blank = unknown"),
    f("R", "sale_screen_verdict", "enum", ["Auction*"], "screen_verdict"),
    f("S", "sale_linked_deal_id", "id", ["Auction*", "Lead"]),
    f("T", "sale_last_run_id", "id", ["(API)"]),
]

runlog_fields = [f(c, k, t, ["(API)"], named=False) for c, k, t in [
    ("A", "run_id", "id"), ("B", "logged_at", "datetime"), ("C", "role", "enum"), ("D", "session", "text"),
    ("E", "tracker", "text"), ("F", "tab", "text"), ("G", "record_id", "id"), ("H", "field", "text"),
    ("I", "action", "enum"), ("J", "before", "text"), ("K", "after", "text"), ("L", "source", "text"),
    ("M", "reason", "text"), ("N", "approval_ref", "text"), ("O", "undo", "text")]]

eval_fields = [f(c, k, t, ["(API)"], named=False) for c, k, t in [
    ("A", "eval_run_id", "id"), ("B", "logged_at", "datetime"), ("C", "eval_id", "id"), ("D", "role", "enum"),
    ("E", "target", "text"), ("F", "score", "number"), ("G", "passed", "bool"), ("H", "n", "int"),
    ("I", "details", "text"), ("J", "golden_version", "text")]]

schema = {
    "version": "1.0.0",
    "updated": "2026-12-01",
    "trackers": {
        "multifamily": {"spreadsheet_id": MF, "title": "Multifamily Investment Tracker"},
        "auction": {"spreadsheet_id": AU, "title": "Sheriff-Sale Auction Tracker"},
    },
    "enums": ENUMS,
    "records": {
        "deal": {"tracker": "multifamily", "tab": "Deals", "header_row": 3, "first_row": 4, "id_field": "deal_id",
                 "id_prefix": "D-", "id_width": 4, "fields": deal_fields},
        "underwriting": {"tracker": "multifamily", "tab": "Underwriting", "header_row": 3, "first_row": 4,
                         "id_field": "uw_deal_id", "read_only": True,
                         "invariant": "row k reads Deals row k; never sort; rank on Dashboard or a filter view",
                         "fields": uw_fields},
        "outreach": {"tracker": "multifamily", "tab": "Outreach Log", "header_row": 7, "first_row": 8, "id_field": "out_id",
                     "id_prefix": "O-", "id_width": 4, "fields": outreach_fields,
                     "note": "Drafts only. Nothing is sent until Agent Queue owner approval = Approved."},
        "task": {"tracker": "multifamily", "tab": "Agent Queue", "header_row": 3, "first_row": 4, "id_field": "task_id",
                 "id_prefix": "T-", "id_width": 3, "fields": task_fields},
        "evidence": {"tracker": "multifamily", "tab": "Evidence", "header_row": 3, "first_row": 4, "id_field": "ev_id",
                     "id_prefix": "E-", "id_width": 4, "fields": evidence_fields,
                     "note": "Rent evidence, rehab estimates, C of O, tax bills: one row per fact with its source"},
        "auction_sale": {"tracker": "auction", "tab": "Sales tracker", "header_row": 1, "first_row": 2, "id_field": "sale_id",
                         "id_prefix": "S-", "id_width": 4, "fields": sale_fields,
                         "note": "*Auction writes are PROPOSED until the owner approves them on Agent Map"},
        "run_log": {"tracker": "multifamily", "tab": "Run Log", "header_row": 3, "first_row": 4, "id_field": "run_id",
                    "append_only": True, "fields": runlog_fields},
        "eval_result": {"tracker": "multifamily", "tab": "Eval Results", "header_row": 3, "first_row": 4,
                        "id_field": "eval_run_id", "append_only": True, "fields": eval_fields},
    },
    "roles": {
        "Lead": {"creates_tasks": True, "may_write": ["deal.deal_stage", "deal.deal_notes", "task.*", "outreach.out_id", "outreach.out_deal_id"],
                 "needs_owner": ["anything sent", "offer/counter/bid", "spend", "Inputs change"]},
        "Sourcer": {"may_write": ["deal.<new rows>", "evidence.*"], "stage_rule": "1 -> 2 only, when ask>0, legal units>0 and a rent>0"},
        "Underwriter": {"may_write": ["deal.deal_units_verified", "deal.deal_rent_source", "deal.deal_inplace_rent",
                                      "deal.deal_annual_taxes", "deal.deal_rehab_budget", "evidence.*"],
                        "only_from": "documents logged in Outreach Log / Evidence"},
        "Reviewer": {"may_write": ["task.task_verdict", "task notes", "eval_result (via run_evals)"]},
        "Outreach": {"may_write": ["outreach.*"], "never": ["send anything"]},
        "Lender": {"may_write": ["task.task_result"]},
        "Auction": {"may_write": ["task.task_result"], "proposed": ["auction_sale.*", "evidence.*"]},
        "Owner": {"may_write": ["*"]},
    },
    "rules": [
        "Address rows by ID (Deal ID, Task ID, Sale ID), never by row number; row numbers change.",
        "Every write appends Run Log rows (one per changed cell) with before/after, source and undo, and sets the row's Last Run ID.",
        "Never sort Underwriting or the Dashboard; never use pasteData on a filtered tab (it skips hidden rows).",
        "Formulas (Underwriting, Dashboard, Deals K, DSCR Proposal) are read-only to agents.",
        "Inputs values change only with the owner's yes, logged on Run Log with approval_ref.",
        "Nothing is sent, offered, bid or spent until Agent Queue owner approval = Approved.",
        "A new session reads Start Here, Agent Map, Health, the open Agent Queue rows and the last 50 Run Log rows before working.",
    ],
}

if __name__ == "__main__":
    json.dump(schema, open("schema.json", "w"), indent=1)
    n = sum(len(r["fields"]) for r in schema["records"].values())
    print("schema.json written:", len(schema["records"]), "records,", n, "fields")
