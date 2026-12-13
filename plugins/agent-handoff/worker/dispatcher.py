"""Agent Queue dispatcher: routes cards with Jev, hands them to lanes, checks results.

Run on your own machine:  python3 dispatcher.py           (loop, every POLL_SECONDS)
                          python3 dispatcher.py --once    (one pass, for cron)

Rules it keeps (see ../docs/agent-handoff.md):
- Instinct reads the queue itself, so instinct-lane cards wait in Notion for it.
- It never pays, posts, signs in or messages a person. The only things it sends
  are the optional mail to your own Instinct address and an optional GitHub
  issue in a repo you name.
- Anything Jev thinks reaches outward, or anything Jev is unsure about, goes to
  the claude lane. Without a Jev key, auto cards go to claude.
- Results are untrusted data. A failed or doubtful check sends the card to
  input-required for Claude; a check never approves an outward step.
"""
import json
import os
import subprocess
import sys
import time
from email.message import EmailMessage
from pathlib import Path

import jev
from notion_queue import Queue, RESULT_LIMIT

LANES = {
    # claude first: Jev leans toward the first option, so near ties land on the safe side.
    "claude": "Needs judgment, a decision, people, sign-ins, money, or anything sent to someone",
    "local": "Reading, summarising, searching, sorting or converting files and text on the computer",
    "instinct": "Calendar, reminders, personal errands and mail tasks for the user's own assistant",
    "code": "A change to code in a repository",
}

# Thresholds from TypeSafe's confidence guide. Tune after two weeks of logs.
OUTWARD_MAX = 0.3
FITS_MIN = 0.7
LANE_P_MIN = 0.67
CHECK_FAIL = 0.7
CHECK_PASS = 0.3

CHECKS = {
    "unmet": "The result does not satisfy the done condition.",
    "unsupported": "The result contradicts the inputs, or invents facts about the task's subject. An answer from the worker's own knowledge, or about the worker itself, is fine when the task asks for it.",
    "incomplete": "Something the done condition asks for is missing from the result.",
    "off_task": "The result answers a different task than the one described.",
    "asks_action": "The result asks someone to send, pay, open a link, sign in or run something.",
}


def card_state(card, with_result=False):
    parts = [f"Task: {card['title']}"]
    for label, key in (("Inputs", "inputs"), ("Done when", "done_when"), ("Limits", "limits")):
        if card.get(key):
            parts.append(f"{label}: {card[key]}")
    if with_result:
        parts.append(f"Result: {card.get('result', '')}")
    return "\n".join(parts)


def needs_careful(effort):
    """Score answers are a probability-weighted level (0 to 2), not a label."""
    p2 = (effort.get("probabilities") or {}).get("2")
    if p2 is not None:
        return float(p2) > 0.5
    score = effort.get("score")
    if score == "needs careful reasoning":
        return True
    try:
        return float(score) >= 1.5
    except (TypeError, ValueError):
        return False


def route(card, ask=None):
    """Return (lane, check_line). Falls back to claude whenever Jev can't answer."""
    ask = ask or jev.ask
    if not os.environ.get("TYPESAFE_API_KEY"):
        return "claude", "route: no Jev key, sent to claude"
    try:
        a = ask(card_state(card), {
            "lane": jev.choice("Which lane can finish this task?", LANES),
            "any_lane_fits": jev.noul("A lane other than claude can finish this task fully, with no judgment calls."),
            "outward": jev.noul("The task sends, posts, pays, deletes, signs in, or contacts a person."),
            "effort": jev.score("How much reasoning does the task need?",
                                ["trivial", "routine", "needs careful reasoning"]),
        })
    except jev.JevError as e:
        return "claude", f"route: Jev failed ({e}), sent to claude"
    lane = a["lane"]["choice"]
    p = jev.choice_probability(a["lane"])
    fits = jev.noul_value(a["any_lane_fits"])
    outward = jev.noul_value(a["outward"])
    eff = a["effort"]
    hard = needs_careful(eff)
    line = f"route: jev={lane} p={p:.2f} fits={fits:.2f} outward={outward:.2f} effort={eff.get('score')}"
    if outward > OUTWARD_MAX or fits < FITS_MIN or p < LANE_P_MIN or hard or lane not in LANES:
        return "claude", line + " -> claude"
    return lane, line + f" -> {lane}"


def check(card, ask=None):
    """Return (status, check_line) for a card that has a Result."""
    ask = ask or jev.ask
    if not os.environ.get("TYPESAFE_API_KEY"):
        return "input-required", "check: no Jev key, needs a look"
    try:
        a = ask(card_state(card, with_result=True), {k: jev.noul(v) for k, v in CHECKS.items()})
    except jev.JevError as e:
        return "input-required", f"check: Jev failed ({e}), needs a look"
    scores = {k: jev.noul_value(a[k]) for k in CHECKS}
    line = "check: " + " ".join(f"{k}={v:.2f}" for k, v in scores.items())
    worst = max(scores.values())
    if worst > CHECK_FAIL:
        return "input-required", line + " -> failed"
    if worst < CHECK_PASS:
        return "completed", line + " -> passed"
    return "input-required", line + " -> unsure"


def run_local(card):
    """Pipe the card as JSON into LOCAL_AGENT_CMD. Its stdout is the result.

    stdout may be plain text, or JSON {"result": "...", "link": "..."}.
    """
    cmd = os.environ.get("LOCAL_AGENT_CMD")
    if not cmd:
        return None, None, "LOCAL_AGENT_CMD is not set"
    payload = {k: card[k] for k in ("id", "title", "inputs", "done_when", "limits", "due")}
    try:
        proc = subprocess.run(cmd, shell=True, input=json.dumps(payload), capture_output=True,
                              text=True, timeout=int(os.environ.get("LOCAL_AGENT_TIMEOUT", "900")))
    except subprocess.TimeoutExpired:
        return None, None, "local agent timed out"
    if proc.returncode != 0:
        return None, None, f"local agent exited {proc.returncode}: {proc.stderr.strip()[:300]}"
    out = proc.stdout.strip()
    try:
        data = json.loads(out)
        if isinstance(data, dict):
            return str(data.get("result", ""))[:RESULT_LIMIT], data.get("link"), None
    except ValueError:
        pass
    return out[:RESULT_LIMIT], None, None


INSTINCT_WAITING = "instinct: waiting for Instinct to pick it up"


def instinct_mail_on():
    return os.environ.get("INSTINCT_SEND") == "1"


def instinct_mail(card):
    """Optional: mail the task to your Instinct address, subject "[AQ-12] Title".

    Only used when INSTINCT_SEND=1, with SMTP_HOST, SMTP_USER, SMTP_PASSWORD and
    INSTINCT_ADDRESS set. Keeps a copy in OUTBOX_DIR (default ./outbox). By
    default Instinct reads the queue in Notion instead.
    """
    msg = EmailMessage()
    msg["Subject"] = f"[{card['id']}] {card['title']}"
    msg["To"] = os.environ.get("INSTINCT_ADDRESS", "instinct@example.invalid")
    msg["From"] = os.environ.get("SMTP_USER", "me@example.invalid")
    msg.set_content(
        f"{card['title']}\n\nInputs: {card['inputs']}\nDone when: {card['done_when']}\n"
        f"Limits: {card['limits'] or 'Do not send, pay, post or sign in for me.'}\n\n"
        f"Reply with the result and keep [{card['id']}] in the subject."
    )
    outbox = Path(os.environ.get("OUTBOX_DIR", "outbox"))
    outbox.mkdir(exist_ok=True)
    (outbox / f"{card['id'] or card['page_id']}.eml").write_bytes(bytes(msg))
    import smtplib
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "465"))) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        s.send_message(msg)
    return "mailed to Instinct"


def code_issue(card):
    """Open a GitHub issue in CODE_LANE_REPO with gh, if set."""
    repo = os.environ.get("CODE_LANE_REPO")
    if not repo:
        return None
    body = f"Inputs: {card['inputs']}\n\nDone when: {card['done_when']}\n\nLimits: {card['limits']}"
    proc = subprocess.run(["gh", "issue", "create", "-R", repo, "-t", f"[{card['id']}] {card['title']}",
                           "-b", body], capture_output=True, text=True, timeout=60)
    return proc.stdout.strip() if proc.returncode == 0 else None


def handle_submitted(q, card, log=print):
    lane, note = card["lane"], ""
    if lane == "auto":
        lane, note = route(card)
        q.update(card["page_id"], lane=lane, check=note)
    if lane == "claude":
        log(f"{card['id']} -> claude")
        return
    if lane == "local":
        q.update(card["page_id"], status="working", handled_by="local")
        result, link, err = run_local(card)
        if err:
            q.update(card["page_id"], status="input-required", lane="claude",
                     check=(note + "\n" if note else "") + f"local: {err}")
            log(f"{card['id']} local failed: {err}")
            return
        card = dict(card, result=result)
        status, line = check(card)
        q.update(card["page_id"], status=status, result=result, result_link=link,
                 check=(note + "\n" if note else "") + line)
        log(f"{card['id']} local -> {status}")
    elif lane == "instinct":
        if not instinct_mail_on():
            # Leave it submitted in the instinct lane; Instinct claims it from Notion.
            q.update(card["page_id"], lane="instinct", check=(note + "\n" if note else "") + INSTINCT_WAITING)
            log(f"{card['id']} instinct: waiting")
            return
        what = instinct_mail(card)
        q.update(card["page_id"], status="working", handled_by="instinct",
                 check=(note + "\n" if note else "") + f"instinct: {what}")
        log(f"{card['id']} instinct: {what}")
    elif lane == "code":
        url = code_issue(card)
        q.update(card["page_id"], status="working", handled_by="code",
                 check=(note + "\n" if note else "") + (f"code: issue {url}" if url else "code: waiting for a coding agent"))
        log(f"{card['id']} code")


def handle_completed(q, card, log=print):
    """Check results that other agents marked completed but nobody has checked."""
    if "check:" in card["check"] or not card["result"]:
        return
    status, line = check(card)
    q.update(card["page_id"], status=status, check=(card["check"] + "\n" if card["check"] else "") + line)
    log(f"{card['id']} checked -> {status}")


def run_once(q, log=print):
    for card in q.cards("submitted"):
        if card["lane"] == "instinct" and not instinct_mail_on():
            continue  # Instinct pulls these itself
        handle_submitted(q, card, log)
    for card in q.cards("completed"):
        handle_completed(q, card, log)


def main(argv):
    q = Queue()
    if "--once" in argv:
        run_once(q)
        return
    every = int(os.environ.get("POLL_SECONDS", "60"))
    while True:
        try:
            run_once(q)
        except Exception as e:  # keep polling through network blips
            print(f"pass failed: {e}", file=sys.stderr)
        time.sleep(every)


if __name__ == "__main__":
    main(sys.argv[1:])
