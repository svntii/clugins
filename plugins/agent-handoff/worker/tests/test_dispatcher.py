import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import dispatcher  # noqa: E402
import jev  # noqa: E402
import notion_queue  # noqa: E402


def card(**kw):
    base = {"page_id": "p1", "id": "AQ-1", "title": "Summarise the lease PDF", "lane": "auto",
            "status": "submitted", "inputs": "lease.pdf", "done_when": "Five bullet summary",
            "limits": "", "result": "", "result_link": "", "check": "", "handled_by": "", "due": ""}
    base.update(kw)
    return base


def route_answers(lane="local", p=0.9, fits=0.9, outward=0.05, effort="0", conf=0.9):
    return {
        "lane": {"choice": lane, "probabilities": {lane: p}, "confidence": p},
        "any_lane_fits": {"noul": fits},
        "outward": {"noul": outward},
        "effort": {"score": effort, "confidence": conf},
    }


def check_answers(**vals):
    out = {k: {"noul": 0.05} for k in dispatcher.CHECKS}
    out.update({k: {"noul": v} for k, v in vals.items()})
    return out


class FakeQueue:
    def __init__(self, by_status):
        self.by_status = by_status
        self.updates = []

    def cards(self, status):
        return self.by_status.get(status, [])

    def update(self, page_id, **fields):
        self.updates.append((page_id, fields))


KEY = {"TYPESAFE_API_KEY": "test"}


class RouteTests(unittest.TestCase):
    def test_no_key_goes_to_claude(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            lane, note = dispatcher.route(card())
        self.assertEqual(lane, "claude")
        self.assertIn("no Jev key", note)

    def test_confident_local(self):
        with mock.patch.dict(os.environ, KEY):
            lane, _ = dispatcher.route(card(), ask=lambda s, q: route_answers())
        self.assertEqual(lane, "local")

    def test_outward_goes_to_claude(self):
        with mock.patch.dict(os.environ, KEY):
            lane, _ = dispatcher.route(card(), ask=lambda s, q: route_answers(outward=0.6))
        self.assertEqual(lane, "claude")

    def test_low_lane_probability_goes_to_claude(self):
        with mock.patch.dict(os.environ, KEY):
            lane, _ = dispatcher.route(card(), ask=lambda s, q: route_answers(p=0.5))
        self.assertEqual(lane, "claude")

    def test_hard_effort_goes_to_claude(self):
        with mock.patch.dict(os.environ, KEY):
            lane, _ = dispatcher.route(card(), ask=lambda s, q: route_answers(effort="2", conf=0.8))
        self.assertEqual(lane, "claude")

    def test_jev_error_goes_to_claude(self):
        def boom(s, q):
            raise jev.JevError("down")
        with mock.patch.dict(os.environ, KEY):
            lane, note = dispatcher.route(card(), ask=boom)
        self.assertEqual(lane, "claude")
        self.assertIn("down", note)

    def test_claude_listed_first(self):
        self.assertEqual(next(iter(dispatcher.LANES)), "claude")


class CheckTests(unittest.TestCase):
    def test_pass(self):
        with mock.patch.dict(os.environ, KEY):
            status, _ = dispatcher.check(card(result="ok"), ask=lambda s, q: check_answers())
        self.assertEqual(status, "completed")

    def test_fail(self):
        with mock.patch.dict(os.environ, KEY):
            status, note = dispatcher.check(card(result="ok"), ask=lambda s, q: check_answers(asks_action=0.9))
        self.assertEqual(status, "input-required")
        self.assertIn("failed", note)

    def test_unsure(self):
        with mock.patch.dict(os.environ, KEY):
            status, note = dispatcher.check(card(result="ok"), ask=lambda s, q: check_answers(unmet=0.5))
        self.assertEqual(status, "input-required")
        self.assertIn("unsure", note)

    def test_no_key_needs_a_look(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            status, _ = dispatcher.check(card(result="ok"))
        self.assertEqual(status, "input-required")


class LaneTests(unittest.TestCase):
    def test_local_lane_runs_command_and_checks(self):
        cmd = f"{sys.executable} -c \"import json,sys; c=json.load(sys.stdin); print(json.dumps({{'result': 'done '+c['id'], 'link': 'https://example.com/r'}}))\""
        q = FakeQueue({})
        env = dict(KEY, LOCAL_AGENT_CMD=cmd)
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(dispatcher.jev, "ask", lambda s, q: check_answers()):
            dispatcher.handle_submitted(q, card(lane="local"), log=lambda *_: None)
        self.assertEqual(q.updates[0][1], {"status": "working", "handled_by": "local"})
        final = q.updates[-1][1]
        self.assertEqual(final["status"], "completed")
        self.assertEqual(final["result"], "done AQ-1")
        self.assertEqual(final["result_link"], "https://example.com/r")

    def test_local_lane_failure_goes_to_claude(self):
        q = FakeQueue({})
        with mock.patch.dict(os.environ, {"LOCAL_AGENT_CMD": "exit 3"}, clear=True):
            dispatcher.handle_submitted(q, card(lane="local"), log=lambda *_: None)
        final = q.updates[-1][1]
        self.assertEqual(final["status"], "input-required")
        self.assertEqual(final["lane"], "claude")

    def test_auto_routes_then_leaves_claude_cards(self):
        q = FakeQueue({})
        with mock.patch.dict(os.environ, {}, clear=True):
            dispatcher.handle_submitted(q, card(), log=lambda *_: None)
        self.assertEqual(len(q.updates), 1)
        self.assertEqual(q.updates[0][1]["lane"], "claude")

    def test_instinct_lane_waits_in_notion_when_mail_is_off(self):
        q = FakeQueue({})
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"OUTBOX_DIR": d}, clear=True), \
                mock.patch("smtplib.SMTP_SSL") as smtp:
            dispatcher.handle_submitted(q, card(lane="instinct"), log=lambda *_: None)
            self.assertEqual(list(Path(d).iterdir()), [])
        smtp.assert_not_called()
        self.assertEqual(q.updates[-1][1], {"lane": "instinct", "check": dispatcher.INSTINCT_WAITING})

    def test_instinct_lane_mails_when_turned_on(self):
        q = FakeQueue({})
        env = {"INSTINCT_SEND": "1", "INSTINCT_ADDRESS": "i@example.com", "SMTP_HOST": "h",
               "SMTP_USER": "u@example.com", "SMTP_PASSWORD": "p"}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, dict(env, OUTBOX_DIR=d), clear=True), \
                mock.patch("smtplib.SMTP_SSL") as smtp:
            dispatcher.handle_submitted(q, card(lane="instinct"), log=lambda *_: None)
            mail = (Path(d) / "AQ-1.eml").read_text()
        smtp.return_value.__enter__.return_value.send_message.assert_called_once()
        self.assertIn("[AQ-1] Summarise the lease PDF", mail)
        self.assertEqual(q.updates[-1][1]["status"], "working")

    def test_run_once_skips_instinct_cards_while_mail_is_off(self):
        q = FakeQueue({"submitted": [card(lane="instinct", check=dispatcher.INSTINCT_WAITING)]})
        with mock.patch.dict(os.environ, {}, clear=True):
            dispatcher.run_once(q, log=lambda *_: None)
        self.assertEqual(q.updates, [])

    def test_completed_cards_get_checked_once(self):
        q = FakeQueue({"completed": [card(status="completed", result="x"),
                                     card(page_id="p2", status="completed", result="y", check="check: done")]})
        with mock.patch.dict(os.environ, KEY), \
                mock.patch.object(dispatcher.jev, "ask", lambda s, q: check_answers()):
            dispatcher.run_once(q, log=lambda *_: None)
        self.assertEqual([u[0] for u in q.updates], ["p1"])


class QueueTests(unittest.TestCase):
    def test_card_from_page_and_update_payload(self):
        page = {"id": "abc", "properties": {
            "Title": {"type": "title", "title": [{"plain_text": "Hi"}]},
            "ID": {"type": "unique_id", "unique_id": {"prefix": "AQ", "number": 7}},
            "Lane": {"type": "select", "select": {"name": "local"}},
            "Status": {"type": "select", "select": None},
        }}
        c = notion_queue.card_from_page(page)
        self.assertEqual((c["id"], c["title"], c["lane"], c["status"]), ("AQ-7", "Hi", "local", "submitted"))

        sent = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout):
            sent.append(json.loads(req.data))
            return Resp(b"{}")

        notion_queue.Queue("t", "db", opener=opener).update("abc", result="x" * 900, status="completed")
        props = sent[0]["properties"]
        self.assertEqual(len(props["Result"]["rich_text"][0]["text"]["content"]), 500)
        self.assertEqual(props["Status"], {"select": {"name": "completed"}})


if __name__ == "__main__":
    unittest.main()
