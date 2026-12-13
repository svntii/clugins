"""Minimal Jev (TypeSafe System One) client. Standard library only.

POST https://api.typesafe.ai/v1/systemone with a Bearer key. A request holds
any number of questions; answers come back keyed by the same ids.
"""
import json
import os
import time
import urllib.error
import urllib.request

API_URL = os.environ.get("TYPESAFE_API_URL", "https://api.typesafe.ai/v1/systemone")
MODEL = os.environ.get("JEV_MODEL", "jev-latest")


class JevError(RuntimeError):
    pass


def choice(instructions, criteria):
    """criteria: dict of label -> description. Jev leans toward the first label."""
    return {"type": "choice", "instructions": instructions, "criteria": criteria}


def noul(instructions):
    return {"type": "noul", "instructions": instructions}


def score(instructions, levels):
    """levels: ordered list of level descriptions, lowest first."""
    return {"type": "score", "instructions": instructions, "criteria": list(levels)}


def ask(state, questions, api_key=None, timeout=30, retries=3, opener=urllib.request.urlopen):
    """Return the response's "answers" dict. Retries 429 and 529 with backoff."""
    key = api_key or os.environ.get("TYPESAFE_API_KEY")
    if not key:
        raise JevError("TYPESAFE_API_KEY is not set")
    body = json.dumps({"model": MODEL, "state": state, "questions": questions}).encode()
    req = urllib.request.Request(
        API_URL,
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    delay = 1.0
    for attempt in range(retries + 1):
        try:
            with opener(req, timeout=timeout) as resp:
                return json.loads(resp.read())["answers"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 529) and attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise JevError(f"Jev returned HTTP {e.code}") from e
        except urllib.error.URLError as e:
            raise JevError(f"Jev unreachable: {e.reason}") from e
    raise JevError("Jev retries exhausted")


def noul_value(answer):
    return float(answer["noul"])


def choice_probability(answer):
    return float(answer["probabilities"][answer["choice"]])
