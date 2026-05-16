"""Adaptive Card builder for HITL approval.

`build_approval_card` produces a *dynamic* Adaptive Card from the pending
approval request(s) the agent framework surfaced — it shows the human exactly
which tool wants to run and with what arguments, lets them add a free-text
note, and offers Approve / Reject.

app.py wraps the returned dict with `CardFactory.adaptive_card(...)`.
"""

from __future__ import annotations

from typing import Any

ADAPTIVE_SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"

_MAX_VALUE_LEN = 300  # cap long argument values (e.g. file content) shown in the card


def _request_facts(request: Any) -> list[dict]:
    """Turn one user_input_request (a Content) into {title, value} facts:
    the tool name, then one row per argument."""
    fc = getattr(request, "function_call", None)
    name = getattr(fc, "name", None) or "unknown tool"
    args = getattr(fc, "arguments", None) or {}
    if isinstance(args, str):                       # arguments are usually a dict
        args = {"arguments": args}
    facts = [{"title": "Tool", "value": str(name)}]
    for key, value in args.items():
        text = str(value)
        if len(text) > _MAX_VALUE_LEN:
            text = text[:_MAX_VALUE_LEN] + " …(truncated)"
        facts.append({"title": str(key), "value": text})
    return facts


def build_approval_card(requests: list, hitl_id: str) -> dict:
    """Build an Adaptive Card asking the human to approve/reject the pending
    tool call(s). `requests` is the agent's `user_input_requests` list.

    The submit click yields `activity.value`:
        {"action": "hitl_approve"|"hitl_reject", "hitl_id": ..., "message": ...}
    """
    body: list[dict] = [
        {
            "type": "TextBlock",
            "text": "⚠️ Approval needed",
            "weight": "Bolder",
            "size": "Medium",
        },
        {
            "type": "TextBlock",
            "text": "The assistant wants to run the following — review and decide:",
            "wrap": True,
            "isSubtle": True,
        },
    ]
    for request in requests:
        body.append({"type": "FactSet", "facts": _request_facts(request)})
    body.append(
        {
            "type": "Input.Text",
            "id": "message",
            "isMultiline": True,
            "label": "Add a message for the assistant (optional)",
            "placeholder": "e.g. approve, but use /tmp instead",
        }
    )
    return {
        "$schema": ADAPTIVE_SCHEMA,
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
        "actions": [
            {
                "type": "Action.Submit",
                "title": "Approve",
                "style": "positive",
                "data": {"action": "hitl_approve", "hitl_id": hitl_id},
            },
            {
                "type": "Action.Submit",
                "title": "Reject",
                "style": "destructive",
                "data": {"action": "hitl_reject", "hitl_id": hitl_id},
            },
        ],
    }
