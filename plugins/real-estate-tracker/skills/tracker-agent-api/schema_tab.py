"""Render schema.json as rows for the tracker's Schema tab (A1:J...). Usage: python3 schema_tab.py > rows.json"""
import json, sys, os
HERE = os.path.dirname(os.path.abspath(__file__))

def rows(schema):
    out = [[f"SCHEMA - the agent API contract (generated from agent-api/schema.json v{schema['version']}; edit the JSON, then re-sync this tab)"],
           ["Address rows by ID, never by row number. Named ranges cover rows 4-1000 of one column (e.g. deal_ask). Writers: roles allowed to write; * = with a rule (see Notes). (API) = set by the API on every write. Formula fields are read-only."],
           ["Record", "Tracker", "Tab", "Column", "Field key", "Named range", "Type", "Allowed values", "Writers", "Notes"]]
    for rname, r in schema["records"].items():
        tracker = schema["trackers"][r["tracker"]]["title"]
        for f in r["fields"]:
            allowed = " / ".join(schema["enums"][f["enum"]]) if f.get("enum") else ""
            if not allowed and f["note"].startswith(("NJ /", "PASS /")):
                allowed = ""
            writers = ", ".join(f["writers"]) if f["writers"] else "-"
            note = ("Formula (read-only). " + f["note"]).strip() if f.get("formula") else f["note"]
            out.append([rname, tracker, r["tab"], f["col"], f["key"], f.get("named_range") or "", f["type"], allowed, writers, note])
    return out

if __name__ == "__main__":
    json.dump(rows(json.load(open(os.path.join(HERE, "schema.json")))), sys.stdout)
