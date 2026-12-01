---
name: tracker-agent-api
description: How any agent (Lead, Sourcer, Underwriter, Reviewer, Outreach, Lender, Auction) reads and writes the Multifamily Investment Tracker and the Sheriff-Sale Auction Tracker so work persists and can be scored. Load before touching either sheet.
---

# Tracker agent API (v1.0.0, 12/1/26)

The sheets stay the database. This folder is the contract and the checks:

| File | What it is |
|---|---|
| `schema.json` | Single source of truth: records, columns, field keys, types, enums, writers, named ranges, roles, rules. Built by `build_schema.py`. |
| `schema_tab.py` | Renders schema.json into rows for the tracker's **Schema** tab (re-sync after any schema change, then log it). |
| `tracker_api.py` | Stdlib helpers: `next_id`, `new_run_id`, `validate_changes`, `run_log_rows`, `check_join`, `underwrite` (independent recompute of the Underwriting tab), `buy_box_check`. |
| `run_evals.py` | Golden + live evals. Writes `evals/results/<run>.jsonl`. |
| `evals/golden.json` | Golden set (version `g1-2026-12-01`). Addresses are placeholders; the buy box is an example to replace with your own. |
| `evals/example-inputs/inputs.json` | Example Inputs values the golden underwriter cases run against. |
| `tests/` | `python3 -m unittest discover -s tests` |

Trackers: set `MF_TRACKER_ID` (multifamily) and `AUCTION_TRACKER_ID` (auction) to your spreadsheet ids, then run `python3 build_schema.py` so `schema.json` carries them. The committed `schema.json` holds placeholders.

## 1. Session pickup (every session, before any write)

1. Read **Start Here**, **Agent Map** (rows 3-22) and **Health**. If Health A2 is not "All checks OK", stop writing and report the CHECK rows.
2. Read open **Agent Queue** rows (Status not Done) and the last 50 **Run Log** rows.
3. Claim a task: set its Status to In progress and Claimed at, logged like any write.

## 2. Records and IDs

| Record | Tab | ID | Notes |
|---|---|---|---|
| deal | Deals (header row 3) | `D-0001` in AB | Last Run ID in AC |
| underwriting | Underwriting | AH mirrors Deals AB | formulas only, never written |
| outreach | Outreach Log (header row 7) | `O-0001` in O | P = Deal ID, Q = Last Run ID |
| task | Agent Queue | `T-001` in A | |
| evidence | Evidence | `E-0001` in A | rent rolls, leases, C of O/ROP, tax bills, rehab estimates |
| auction_sale | Sales tracker (auction) | `S-0001` in A | P-T added 12/1 |
| run_log / eval_result | Run Log / Eval Results | run ID | append-only |

- Find a row by its ID (or a named range such as `deal_id`, `deal_ask`, `sale_status`), never by a remembered row number.
- New row: `next_id(existing_ids, prefix, width)`. IDs are never reused or edited.
- Rehab estimates and rent estimates also get an Evidence row with `ev_method`.

## 3. Writing (the protocol)

1. Build the change list: `[{"record_id", "field", "before", "after", "source", "reason"}]`.
2. `validate_changes(schema, role, record, changes, row_context)` must return `[]`. It blocks formula columns, wrong writers, ID edits, bad enums/types/URLs, and Sourcer stage moves other than 1 to 2 with ask, units and rent > 0.
3. Re-read the target cells right before writing; abort if `before` no longer matches.
4. Write with `update_values` (never `pasteData` on a filtered tab: it skips hidden rows).
5. Append `run_log_rows(...)` to **Run Log**; set the row's Last Run ID.
6. Read back the cells and Health A2.

Never: sort Underwriting or the Dashboard; type over formulas; change Inputs values, a deal's stage (except the Sourcer 1 to 2 rule) or signal without the owner's yes; send, offer, bid or spend before Agent Queue owner approval = Approved.

## 4. Roles (who writes what)

See `schema.json` `roles` and Agent Map. Short form: Lead = stage, notes, tasks, IDs; Sourcer = new deal rows + evidence; Underwriter = H, J, L, R, U only from logged documents; Reviewer = verdicts + eval results; Outreach = Outreach Log drafts; Lender = task result; Auction = task result (sheet writes PROPOSED, need owner yes); Owner = anything.

## 5. Snapshot (for live evals)

Read these ranges (rows 4-107 today; extend as Deals grows) and save them into `evals/snapshots/<date>/`, copying the 2026-12-01 files' shapes:
- `deals_BF.json`: Deals B:F as a list of rows; `deals_HV.json`: Deals H:U; `deals_Y.json`: Deals Y.
- `inputs.json`: a dict of Inputs named values (`RateBase`, `DownPct`, `PIFactor`, ...) plus `_source`.
- `uw_outputs.json`: one dict per Underwriting row, `{max_price: J, target: L, neg_score: M, opening: N, signal: W}`.

## 6. Evals

```
python3 run_evals.py --snapshot evals/snapshots/<date> --run-id R-<UTC>-reviewer-eval
```

| Eval | Checks |
|---|---|
| golden.sourcer_buy_box | buy-box screen vs fixed cases |
| golden.underwriter | recompute vs known sheet outputs |
| golden.permissions | validate_changes allows/blocks the right writes |
| live.underwriter_recompute | every Underwriting row vs independent recompute |
| live.sourcer_stage_rule | stage 2+ rows have ask, units, rent |
| live.rent_labeled | every rent has a valid source label |
| live.sourcer_in_buy_box | open pipeline inside the (draft) buy box |
| live.units_verified_stage3 | stage-3 deals with verified legal units |
| live.rent_estimate_error | estimate vs later rent roll (needs Evidence rows) |

Append the printed rows to **Eval Results**; never overwrite earlier runs. Area-risk join correctness is a live sheet check (Health H11), as is the Underwriting/Deals join (H01, H02).
