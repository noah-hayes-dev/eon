"""Interpretation contract: the only door between a model's output and a goal.

Contract id: eon.interpretation/1. The model (any model, or a mock) returns a
JSON object with exactly the goal_v1 keys. This module does not trust it.
The agent validates every field itself, decides, and records the decision.
Model confidence is not part of the model output and is never consulted for
any decision; if a caller supplies one it is stored as advisory metadata only."""
import hashlib
import json
import re

from . import core, goals

CONTRACT = "eon.interpretation/1"
VALIDATOR_VERSION = "1"

MODEL_KEYS = ("action", "source", "query", "url", "schedule", "time_hint", "needs_clarification")
ACTIONS = ("watch", "remind", "unknown")
MODEL_SOURCES = ("hackernews", "wikipedia", "url")
MODEL_SCHEDULES = ("hourly", "daily", "weekly", "once")
TIME_HINTS = ("morning", "noon", "evening", "night")
SOURCE_MAP = {"hackernews": "hn", "wikipedia": "wikipedia"}
MAX_QUERY = 200

# Outcomes. Only ACCEPTED creates a goal.
ACCEPTED = "ACCEPTED"
NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
REJECTED_INVALID = "REJECTED_INVALID"
UNSUPPORTED = "UNSUPPORTED"
NOT_A_GOAL = "NOT_A_GOAL"
DUPLICATE = "DUPLICATE"
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"

_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_LATIN = re.compile(r"[A-Za-z]")
_ARABIZI = re.compile(r"[A-Za-z]*[235789][A-Za-z]+|[A-Za-z]+[235789][A-Za-z]*")
_ARABIZI_WORDS = {"ana", "ayez", "3ayez", "3ayz", "ayz", "fi", "ba2a", "7aga", "habibi", "ezay", "eh", "msh", "mesh",
                  "da", "di", "keda", "yaany", "yani", "law", "samaht", "momken", "zakkarni", "fakkarni", "ndhar"}


def detect_language(text: str) -> str:
    """Agent-side script heuristic. Recorded for audit, never used to authorize anything."""
    ar, lat = bool(_ARABIC.search(text)), bool(_LATIN.search(text))
    if ar and lat:
        return "mixed"
    if ar:
        return "arabic"
    if lat:
        words = re.findall(r"[A-Za-z0-9]+", text.lower())
        if any(w in _ARABIZI_WORDS for w in words) or any(_ARABIZI.fullmatch(w) for w in re.findall(r"[A-Za-z0-9]+", text)):
            return "arabizi"
        return "english"
    return "other"


def parse_model_output(raw):
    """raw: str/bytes JSON or a dict. Returns (obj, error)."""
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None, "model output is not valid UTF-8"
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None, "model output is not valid JSON"
    if not isinstance(raw, dict):
        return None, "model output is not a JSON object"
    return raw, None


def _is_str_or_none(v):
    return v is None or isinstance(v, str)


def validate(obj: dict) -> dict:
    """Pure function. Returns {status, reasons, clarification, spec}. spec is set only when ACCEPTED."""
    reasons = []
    keys = set(obj)
    missing = [k for k in MODEL_KEYS if k not in keys]
    extra = sorted(keys - set(MODEL_KEYS))
    if missing:
        reasons.append(f"missing fields: {', '.join(missing)}")
    if extra:
        reasons.append(f"unexpected fields: {', '.join(extra)}")
    if missing or extra:
        return _out(REJECTED_INVALID, reasons)
    for k in ("source", "query", "url", "schedule", "time_hint", "needs_clarification"):
        if not _is_str_or_none(obj[k]):
            reasons.append(f"{k} must be a string or null")
    if not isinstance(obj["action"], str) or obj["action"] not in ACTIONS:
        reasons.append("action is not one of watch, remind, unknown")
    if obj["source"] is not None and obj["source"] not in MODEL_SOURCES:
        reasons.append("source is not one of hackernews, wikipedia, url, null")
    if obj["schedule"] is not None and obj["schedule"] not in MODEL_SCHEDULES:
        reasons.append("schedule is not one of hourly, daily, weekly, once, null")
    if obj["time_hint"] is not None and obj["time_hint"] not in TIME_HINTS:
        reasons.append("time_hint is not one of morning, noon, evening, night, null")
    for k in ("query", "url", "needs_clarification"):
        v = obj[k]
        if isinstance(v, str) and (_CTRL.search(v) or len(v) > MAX_QUERY):
            reasons.append(f"{k} has control characters or is longer than {MAX_QUERY}")
    if reasons:
        return _out(REJECTED_INVALID, reasons)

    action = obj["action"]
    if action == "unknown":
        return _out(NOT_A_GOAL, ["the sentence was not read as a goal"])
    if action == "remind":
        return _out(UNSUPPORTED, ["action 'remind' is not implemented: EON has no reminder tool"])
    # action == watch. The agent decides what is missing, whatever the model claimed.
    need = []
    src = obj["source"]
    query = (obj["query"] or "").strip()
    url = (obj["url"] or "").strip()
    if src is None:
        need.append("which source to watch")
    elif src in SOURCE_MAP and not query:
        need.append("what topic or page title to watch")
    elif src == "url" and not url:
        need.append("which web address to watch")
    if obj["schedule"] is None:
        need.append("how often to check")
    if obj["needs_clarification"] is not None and not need:
        need.append(obj["needs_clarification"].strip() or "more detail")
    hint = obj["time_hint"]
    hint_q = (f"EON cannot check at a time of day ({HINT_TEXT[hint]}). Do you want it to check every {obj['schedule']} at whatever time "
              f"it runs? If so, say it again without the time of day") if hint is not None and obj["schedule"] else None
    if need:
        if hint is not None:
            need.append(f"EON cannot check at a time of day ({HINT_TEXT[hint]}); leave it out")
        return _out(NEEDS_CLARIFICATION, ["required information is missing or the model asked for it"], "; ".join(need))
    if obj["schedule"] == "once":
        return _out(UNSUPPORTED, ["schedule 'once' is not supported for watch goals"])
    if hint_q:
        return _out(NEEDS_CLARIFICATION, ["time of day is not supported, so the instruction is not accepted as stated"], hint_q)
    if src == "url":
        if not re.match(r"^https?://[^\s]+$", url) or not re.search(r"(rss|atom|feed|\.xml)", url, re.I):
            return _out(UNSUPPORTED, ["source 'url' is only accepted as an explicit http(s) RSS/Atom feed address; watching an arbitrary web page is not implemented"])
        spec = {"source_type": "feed", "source_arg": url, "every": obj["schedule"], "text": f"Watch feed {url}"}
    else:
        spec = {"source_type": SOURCE_MAP[src], "source_arg": query, "every": obj["schedule"],
                "text": f"Watch {'Hacker News' if src == 'hackernews' else 'Wikipedia page'}: {query}"}
    out = _out(ACCEPTED, ["all fields validated by the agent"])
    out["spec"] = spec
    out["discarded"] = _discarded(obj, src)
    return out


def _out(status, reasons, clarification=None):
    return {"status": status, "reasons": reasons, "clarification": clarification, "spec": None, "discarded": []}


# Fields the agent accepts as valid input and then does not act on. Every one must be reported, never dropped silently.
# time_hint is NOT here: a time of day is part of the user's instruction, so it is never accepted-and-dropped (see design/TIME_HINT_DECISION.md).
HINT_TEXT = {"morning": "in the morning", "noon": "around noon", "evening": "in the evening", "night": "at night"}


def _discarded(obj, src):
    """Non-null model fields that are valid but not used to build the goal. Returns [{field, value, reason}]."""
    d = []
    if src in SOURCE_MAP and obj["url"] not in (None, ""):
        d.append({"field": "url", "value": obj["url"], "reason": f"a web address is not used for source '{src}'"})
    if src == "url" and obj["query"] not in (None, ""):
        d.append({"field": "query", "value": obj["query"], "reason": "a topic is not used when watching a web address"})
    return d


def _find_duplicate(store, spec):
    row = store.db.execute(
        "SELECT id FROM goals WHERE state='RUNNING' AND source_type=? AND lower(source_arg)=lower(?) AND every_seconds=?",
        (spec["source_type"], spec["source_arg"], core.EVERY[spec["every"]])).fetchone()
    return row["id"] if row else None


def interpret(store, text: str, model, model_id: str = "unspecified", model_version: str = "unspecified",
              confidence=None, is_mock: bool = True):
    """model: callable(text) -> raw output (JSON str/bytes or dict). Returns the decision record.

    Writes one 'interpretation' event and one audit row for every call, whatever the outcome.
    Creates a goal only when the decision is ACCEPTED and no running duplicate exists."""
    if not isinstance(text, str) or not text.strip():
        raise core.InvalidInput("input text is empty")
    prov = {"input_text": text, "input_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "language_detected": detect_language(text), "model_id": model_id, "model_version": model_version,
            "is_mock": is_mock, "validator_version": VALIDATOR_VERSION, "contract": CONTRACT}
    eid = core.new_id("ev")
    raw, err, decision = None, None, None
    try:
        raw = model(text)
    except Exception as e:  # any failure to get output is "unavailable", never a crash, never a goal
        decision = _out(MODEL_UNAVAILABLE, [f"model call failed: {type(e).__name__}"])
    if decision is None and raw is None:
        decision = _out(MODEL_UNAVAILABLE, ["model returned nothing"])
    if decision is None:
        obj, err = parse_model_output(raw)
        decision = _out(REJECTED_INVALID, [err]) if err else validate(obj)
        if not err:
            prov["model_output"] = obj
    goal_id = None
    if decision["status"] == ACCEPTED:
        dup = _find_duplicate(store, decision["spec"])
        if dup:
            decision = _out(DUPLICATE, [f"an identical running goal already exists: {dup}"])
            goal_id = dup
        else:
            prov["discarded"] = decision["discarded"]
            goal_id = goals.add_goal(store, decision["spec"]["text"], decision["spec"]["source_type"],
                                     decision["spec"]["source_arg"], decision["spec"]["every"],
                                     origin={"origin": "interpretation", "original_instruction": text,
                                             "interpretation_event_id": eid, "provenance": prov})
    conf = confidence if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and 0 <= confidence <= 1 else None
    rec = {"contract": CONTRACT, "status": decision["status"], "validation_status": "PASSED" if decision["status"] in (ACCEPTED, DUPLICATE) else "NOT_PASSED",
           "reasons": decision["reasons"], "required_clarification": decision["clarification"], "goal_id": goal_id,
           "confidence_advisory": conf, "discarded": decision.get("discarded", []), "provenance": prov}
    store.event("interpret", "interpretation", rec, eid=eid)
    store.audit("interpret", "interpretation." + decision["status"].lower(), {"event": eid, "goal": goal_id, "input_sha256": prov["input_sha256"]})
    rec["event_id"] = eid
    return rec
