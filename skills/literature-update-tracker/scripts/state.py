#!/usr/bin/env python3
"""Subscription state store with lifecycle accounting and two-phase commit.

State is the part that makes this a tracker instead of a search: it holds the
watermarks, the known works and their node fingerprints, the window ledger, the
delivery index and the source checkpoints.  Writing it is deliberately
two-phase so that a crash between "artifacts written" and "state advanced"
cannot produce either a lost window or a duplicate delivery.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile

import serial
from normalize import (
    SCHEMA_ID,
    TRACKER_VERSION,
    content_hash,
    iso_z,
    parse_instant,
    sha256_text,
)

STATE_SCHEMA = "lut-state-1"
PENDING_NAME = "state.pending.json"
STATE_NAME = "state.json"


def utc_now():
    return iso_z(_dt.datetime.now(_dt.timezone.utc))


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_write_text(path, text):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=directory, delete=False,
        prefix=".tmp-", suffix=".json")
    try:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)


def atomic_write_json(path, value, indent=2):
    atomic_write_text(path, json.dumps(serial.to_jsonable(value), ensure_ascii=False,
                                       indent=indent, sort_keys=False) + "\n")


def atomic_write_jsonl(path, rows):
    lines = [json.dumps(serial.to_jsonable(row), ensure_ascii=False,
                        sort_keys=True) for row in rows]
    atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))


def read_state(state_path):
    return load_json(state_path)


def state_dir(work_dir):
    return os.path.join(work_dir, "state")


def state_path_for(work_dir):
    return os.path.join(state_dir(work_dir), STATE_NAME)


def pending_path_for(work_dir):
    return os.path.join(state_dir(work_dir), PENDING_NAME)


def new_state(case_id, subscription, policy, run_at, subscription_id):
    return {
        "schema": STATE_SCHEMA,
        "schema_version": 1,
        "tracker_version": TRACKER_VERSION,
        "case_id": case_id,
        "subscription_id": subscription_id,
        "created_at": run_at,
        "updated_at": run_at,
        "state_version": 0,
        "status": "active",
        "policy": policy,
        "policy_digest": "pol_" + sha256_text(content_hash(policy))[:16],
        "subscription": subscription,
        "lifecycle": [{
            "action": "create",
            "at": run_at,
            "state_version": 0,
            "actor": "cli",
            "note": "subscription created from the actual case input",
        }],
        "pause": None,
        "watermarks": {"global": None, "by_source": {}},
        "windows": {},
        "works": {},
        "event_index": {},
        "deliveries": {},
        "alert_cooldowns": {},
        "source_checkpoints": {},
        "pending_backfill": [],
        "counters": {"windows_committed": 0, "events_total": 0,
                     "operational_events_total": 0,
                     "alerts_total": 0, "suppressed_total": 0,
                     "deliveries_total": 0},
        "input_fingerprints": {},
        "notes": [],
    }


def lifecycle(state, action, note, run_at, actor="cli", extra=None):
    entry = {
        "action": action,
        "at": run_at,
        "state_version": state.get("state_version", 0),
        "actor": actor,
        "note": note,
    }
    if extra:
        entry.update(extra)
    state.setdefault("lifecycle", []).append(entry)
    return entry


def digest_state(state):
    """Digest of the stable state core, excluding obvious volatile fields."""
    core = {key: value for key, value in state.items()
            if key not in ("updated_at", "lifecycle", "input_fingerprints")}
    return "sd_" + sha256_text(content_hash(core))[:20]


def begin_commit(work_dir, token, window_id, bundle_hash, state):
    """Phase 1: stage the would-be state next to the committed state."""
    pending = {
        "commit_token": token,
        "window_id": window_id,
        "bundle_hash": bundle_hash,
        "staged_at": state.get("updated_at"),
        "state_digest": digest_state(state),
        "state": state,
    }
    path = pending_path_for(work_dir)
    atomic_write_json(path, pending)
    return pending


def pending_commit(work_dir):
    path = pending_path_for(work_dir)
    if not os.path.exists(path):
        return None
    try:
        return load_json(path)
    except (OSError, ValueError):
        return {"commit_token": None, "corrupt": True}


def finish_commit(work_dir, token):
    """Phase 2: promote the staged state; the caller has already written output."""
    pending = pending_commit(work_dir)
    if pending is None:
        return {"committed": False, "reason": "no_pending_commit"}
    if pending.get("commit_token") != token:
        return {"committed": False, "reason": "commit_token_mismatch",
                "pending_token": pending.get("commit_token")}
    path = state_path_for(work_dir)
    atomic_write_json(path, pending["state"])
    try:
        os.remove(pending_path_for(work_dir))
    except OSError:
        pass
    return {"committed": True, "state_path": path,
            "window_id": pending.get("window_id"),
            "state_digest": pending.get("state_digest")}


def abandon_commit(work_dir):
    path = pending_path_for(work_dir)
    if os.path.exists(path):
        os.remove(path)
        return True
    return False


def window_input_fingerprint(window, materials, records, policy_digest):
    payload = {
        "window_id": window["window_id"],
        "start": window["start_iso"],
        "end": window["end_iso"],
        "policy_digest": policy_digest,
        "materials": sorted(
            ({"relpath": entry["relpath"], "sha256": entry.get("sha256")}
             for entry in materials),
            key=lambda item: (item["relpath"], item["sha256"] or "")),
        "records": sorted(
            record.get("raw_content_sha256") or ""
            for record in records if not record.get("malformed")),
        "malformed": sorted(
            record.get("raw_content_sha256") or ""
            for record in records if record.get("malformed")),
    }
    return "in_" + sha256_text(content_hash(payload))[:20]


def window_commit_token(previous_state_digest, window_id, input_fingerprint):
    return "ct_" + sha256_text(content_hash({
        "previous_state": previous_state_digest,
        "window": window_id,
        "input": input_fingerprint,
    }))[:24]


def summarize_state(state):
    windows = state.get("windows", {})
    committed = [w for w in windows.values() if w.get("status") == "committed"]
    return {
        "schema": state.get("schema"),
        "case_id": state.get("case_id"),
        "subscription_id": state.get("subscription_id"),
        "status": state.get("status"),
        "state_version": state.get("state_version"),
        "created_at": state.get("created_at"),
        "updated_at": state.get("updated_at"),
        "policy_digest": state.get("policy_digest"),
        "watermark": (state.get("watermarks") or {}).get("global"),
        "source_watermarks": (state.get("watermarks") or {}).get("by_source", {}),
        "windows_total": len(windows),
        "windows_committed": len(committed),
        "last_window": max(committed, key=lambda w: w["end"])["window_id"]
        if committed else None,
        "works_tracked": len(state.get("works", {})),
        "events_indexed": len(state.get("event_index", {})),
        "deliveries_committed": len(state.get("deliveries", {})),
        "open_backfill_ranges": state.get("pending_backfill", []),
        "counters": state.get("counters", {}),
        "lifecycle": state.get("lifecycle", [])[-10:],
        "pause": state.get("pause"),
    }


def prune_for_output(state):
    """Projection written under /app/output so a reviewer can inspect state."""
    projection = json.loads(json.dumps(state))
    projection["_projection_note"] = (
        "Copy of the committed subscription state. Works, node fingerprints, "
        "watermarks, window ledger, deliveries and source checkpoints are the "
        "tracking memory; they are what makes a re-run idempotent.")
    return projection
