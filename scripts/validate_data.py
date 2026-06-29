"""
Lightweight schema validator for terengganu_dataset.json.
Called by main.py before accepting admin writes.
"""
from __future__ import annotations
from typing import Any


def validate(data: Any) -> list[str]:
    """Return a list of error strings (empty = valid)."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Root must be a JSON object"]
    if "state" not in data:
        errors.append("Missing top-level 'state' key")
    parls = data.get("parliaments", {})
    if not isinstance(parls, dict):
        errors.append("'parliaments' must be an object")
        return errors
    for pk, parl in parls.items():
        if not isinstance(parl, dict):
            errors.append(f"Parliament {pk}: must be object")
            continue
        for dk, dun in parl.get("duns", {}).items():
            if not isinstance(dun, dict):
                errors.append(f"DUN {dk} in parliament {pk}: must be object")
    return errors
