#!/usr/bin/env python3
"""Lossless JSON round-trip for records and windows.

Frozen per-window ledgers must be replayable months later, so datetimes are
serialized with an explicit ``$instant`` sentinel instead of relying on field
names.  A reviewer can read the JSON; ``replay`` can rebuild identical objects.
"""

from __future__ import annotations

import datetime as _dt
import json

from normalize import iso_z, parse_instant


def to_jsonable(value):
    if isinstance(value, _dt.datetime):
        return {"$instant": iso_z(value)}
    if isinstance(value, _dt.date):
        return {"$date": value.isoformat()}
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    return value


def from_jsonable(value):
    if isinstance(value, dict):
        if set(value) == {"$instant"}:
            parsed, _, _ = parse_instant(value["$instant"])
            return parsed
        if set(value) == {"$date"}:
            return value["$date"]
        return {k: from_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_jsonable(v) for v in value]
    return value


def dumps(value, indent=2):
    return json.dumps(to_jsonable(value), ensure_ascii=False, indent=indent,
                      sort_keys=False) + "\n"


def loads(text):
    return from_jsonable(json.loads(text))
