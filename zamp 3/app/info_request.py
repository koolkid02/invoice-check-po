"""Needs-more-info triggers and the carrier message draft (Q27-03, D-06, D-07).

Code decides when needs_info applies: only when the outcome is review and a trigger fires.
The draft is built from trigger descriptions only, never from PDF text. The LLM draft is accepted only
when it is short, names every missing item and candidate ID, and contains no check identifier.
Otherwise the fixed template is used. A person must still click Send.
"""

from __future__ import annotations

import json
import logging
import re

from app import checks as ch
from app import llm_extract
from app.config import llm_settings

log = logging.getLogger(__name__)

MESSAGE_LIMIT = 1000
CHECK_ID_PATTERN = re.compile(r"\bC\d\b")
MESSAGE_SCHEMA = {
    "type": "object",
    "properties": {"message": {"type": "string"}},
    "required": ["message"],
    "additionalProperties": False,
}


def triggers_for(checks: list[dict], fields: dict, extract_error: str | None,
                 candidate_ids: list[str], outcome: str) -> list[dict]:
    """Trigger descriptions for a review outcome. Empty for any other outcome."""
    if outcome != "review":
        return []
    triggers: list[dict] = []
    if extract_error is not None:
        triggers.append({"kind": "unreadable"})
        return triggers
    results = {c["id"]: c["result"] for c in checks}
    if results.get("C1") == ch.REVIEW:
        labels = ch.missing_labels(fields)
        if labels:
            triggers.append({"kind": "missing_fields", "labels": labels})
    if results.get("C3") == ch.REVIEW and len(candidate_ids) >= 2:
        triggers.append({"kind": "ambiguous_load", "ids": list(candidate_ids)})
    return triggers


def _template_sentences(triggers: list[dict]) -> list[str]:
    sentences: list[str] = []
    for trigger in triggers:
        if trigger["kind"] == "missing_fields":
            sentences.append(
                "We could not find these details on your invoice: "
                f"{', '.join(trigger['labels'])}. Please upload a corrected PDF that shows them clearly."
            )
        elif trigger["kind"] == "ambiguous_load":
            sentences.append(
                f"Your invoice could match more than one load ({', '.join(trigger['ids'])}). "
                "Please upload a corrected PDF that shows the Load ID and BOL for the load you are billing."
            )
        elif trigger["kind"] == "unreadable":
            sentences.append(
                "We could not read your PDF. It may be a scan, a picture, or not an invoice. "
                "Please upload a text-based PDF of your invoice."
            )
    return sentences


def template_message(triggers: list[dict]) -> str:
    return " ".join(_template_sentences(triggers))[:MESSAGE_LIMIT]


def _trigger_descriptions(triggers: list[dict]) -> str:
    lines = []
    for trigger in triggers:
        if trigger["kind"] == "missing_fields":
            lines.append(f"Missing details: {', '.join(trigger['labels'])}.")
        elif trigger["kind"] == "ambiguous_load":
            lines.append(f"Candidate load IDs: {', '.join(trigger['ids'])}.")
        elif trigger["kind"] == "unreadable":
            lines.append("The PDF could not be read as text.")
    return "\n".join(lines)


def _acceptable(message: str, triggers: list[dict]) -> bool:
    if not message.strip() or len(message) > MESSAGE_LIMIT:
        return False
    if CHECK_ID_PATTERN.search(message):
        return False
    lowered = message.lower()
    for trigger in triggers:
        required = trigger.get("labels", []) + trigger.get("ids", [])
        if any(item.lower() not in lowered for item in required):
            return False
    return True


def draft_message(triggers: list[dict], thresholds: dict) -> str:
    """Drafted carrier message. Returns the template when the AI is off, fails, or the draft is rejected."""
    fallback = template_message(triggers)
    if not triggers:
        return fallback
    settings = llm_settings()
    if settings["disabled"] or not settings["api_key"]:
        return fallback
    prompt = (
        "Write a short, polite message to a freight carrier. The message asks them to send a corrected "
        "PDF. Name every item below. Do not use any code such as C1 or C3. Do not mention PDF text. "
        "Return one JSON object with the single key message.\n"
        f"Items:\n{_trigger_descriptions(triggers)}\n"
    )
    try:
        raw = llm_extract.call_json(prompt, MESSAGE_SCHEMA, settings, thresholds["llm_timeout_seconds"])
        message = json.loads(raw).get("message")
    except Exception as exc:
        log.warning("Draft message fell back to the template: %s", type(exc).__name__)
        return fallback
    if not isinstance(message, str) or not _acceptable(message, triggers):
        log.warning("Draft message fell back to the template: draft did not pass checks")
        return fallback
    return message.strip()
