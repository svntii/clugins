"""Read and write cards in the Agent Queue Notion database. Standard library only.

Needs NOTION_TOKEN (an internal integration shared with the Agent Queue
database only) and NOTION_QUEUE_DB (the database id).
"""
import json
import os
import urllib.request

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
RICH_TEXT_LIMIT = 2000  # Notion's limit per rich text item
RESULT_LIMIT = 500      # protocol limit for the Result field


def _plain(prop):
    if not prop:
        return ""
    kind = prop.get("type")
    if kind in ("title", "rich_text"):
        return "".join(part.get("plain_text", "") for part in prop.get(kind, []))
    if kind == "select":
        return (prop.get("select") or {}).get("name", "")
    if kind == "url":
        return prop.get("url") or ""
    if kind == "unique_id":
        uid = prop.get("unique_id") or {}
        return f"{uid.get('prefix') or 'AQ'}-{uid.get('number')}" if uid.get("number") else ""
    if kind == "date":
        return (prop.get("date") or {}).get("start", "")
    return ""


def card_from_page(page):
    props = page.get("properties", {})
    return {
        "page_id": page["id"],
        "id": _plain(props.get("ID")),
        "title": _plain(props.get("Title")),
        "lane": _plain(props.get("Lane")) or "auto",
        "status": _plain(props.get("Status")) or "submitted",
        "inputs": _plain(props.get("Inputs")),
        "done_when": _plain(props.get("Done when")),
        "limits": _plain(props.get("Limits")),
        "result": _plain(props.get("Result")),
        "result_link": _plain(props.get("Result link")),
        "check": _plain(props.get("Check")),
        "handled_by": _plain(props.get("Handled by")),
        "due": _plain(props.get("Due")),
    }


def text(value, limit=RICH_TEXT_LIMIT):
    value = (value or "")[:limit]
    return {"rich_text": [{"type": "text", "text": {"content": value}}] if value else []}


def select(name):
    return {"select": {"name": name} if name else None}


class Queue:
    def __init__(self, token=None, database_id=None, opener=urllib.request.urlopen):
        self.token = token or os.environ.get("NOTION_TOKEN")
        self.database_id = database_id or os.environ.get("NOTION_QUEUE_DB")
        if not self.token or not self.database_id:
            raise RuntimeError("Set NOTION_TOKEN and NOTION_QUEUE_DB")
        self.opener = opener

    def _call(self, method, path, payload=None):
        req = urllib.request.Request(
            f"{API}{path}",
            data=json.dumps(payload).encode() if payload is not None else None,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Notion-Version": VERSION,
                "Content-Type": "application/json",
            },
        )
        with self.opener(req, timeout=30) as resp:
            return json.loads(resp.read())

    def cards(self, status):
        payload = {"filter": {"property": "Status", "select": {"equals": status}}, "page_size": 50}
        data = self._call("POST", f"/databases/{self.database_id}/query", payload)
        return [card_from_page(p) for p in data.get("results", [])]

    def update(self, page_id, **fields):
        """fields: lane, status, handled_by, result, result_link, check, limits."""
        props = {}
        if "lane" in fields:
            props["Lane"] = select(fields["lane"])
        if "status" in fields:
            props["Status"] = select(fields["status"])
        if "handled_by" in fields:
            props["Handled by"] = select(fields["handled_by"])
        if "result" in fields:
            props["Result"] = text(fields["result"], RESULT_LIMIT)
        if "result_link" in fields:
            props["Result link"] = {"url": fields["result_link"] or None}
        if "check" in fields:
            props["Check"] = text(fields["check"])
        if "limits" in fields:
            props["Limits"] = text(fields["limits"])
        return self._call("PATCH", f"/pages/{page_id}", {"properties": props})
