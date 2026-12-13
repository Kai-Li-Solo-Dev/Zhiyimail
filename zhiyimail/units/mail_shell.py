import hashlib
import json
import subprocess


def apply_delta_to_labels(
    current_labels: list[str],
    add_labels: list[str],
    remove_labels: list[str],
) -> list[str]:
    updated = (set(current_labels) - set(remove_labels)) | set(add_labels)
    return sorted(updated)


def reverse_delta_to_labels(
    current_labels: list[str],
    add_labels: list[str],
    remove_labels: list[str],
) -> list[str]:
    return apply_delta_to_labels(current_labels, remove_labels, add_labels)


def make_wal_entry(plan_hash: str, op: dict) -> dict:
    return {
        "plan_hash": str(plan_hash),
        "message_id": str(op.get("message_id", "")),
        "add_labels": list(op.get("add_labels", [])),
        "remove_labels": list(op.get("remove_labels", [])),
        "action": "apply",
    }


def verify_plan_ready(plan: dict) -> bool:
    if not isinstance(plan, dict):
        return False
    plan_hash = plan.get("plan_hash")
    ops = plan.get("operations")
    checks = [
        plan.get("status") == "READY",
        isinstance(plan_hash, str),
        bool(plan_hash),
        isinstance(ops, list),
    ]
    if not all(checks):
        return False
    raw = json.dumps(ops, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    expected = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return expected == plan_hash


def apply_ops_to_mailbox(
    mailbox: dict[str, list[str]],
    plan_hash: str,
    ops: list[dict],
) -> dict:
    wal_entries = []
    skipped_ids = []
    for op in ops:
        mid = str(op.get("message_id", ""))
        if mid not in mailbox:
            skipped_ids.append(mid)
            continue
        mailbox[mid] = apply_delta_to_labels(
            mailbox[mid],
            op.get("add_labels", []),
            op.get("remove_labels", []),
        )
        wal_entries.append(make_wal_entry(plan_hash, op))
    return {"wal_entries": wal_entries, "skipped_ids": skipped_ids}


def execute_delta_plan(
    mailbox: dict[str, list[str]], plan: dict, dry_run: bool
) -> dict:
    if not verify_plan_ready(plan):
        return {
            "ok": False, "error": "invalid_or_unfinalized_plan",
            "applied": 0, "wal_entries": [],
        }
    plan_hash, ops = plan["plan_hash"], plan["operations"]
    if dry_run:
        preview = [make_wal_entry(plan_hash, op) for op in ops]
        return {
            "ok": True, "dry_run": True,
            "applied": len(preview), "wal_entries": preview,
        }
    res = apply_ops_to_mailbox(mailbox, plan_hash, ops)
    return {
        "ok": True, "dry_run": False,
        "applied": len(res["wal_entries"]),
        "wal_entries": res["wal_entries"], "skipped_ids": res["skipped_ids"],
    }


def rollback_from_wal(
    mailbox: dict[str, list[str]], wal_entries: list[dict]
) -> dict:
    rolled_back = 0
    skipped_ids = []
    for entry in reversed(wal_entries):
        if entry.get("action") != "apply":
            continue
        mid = str(entry.get("message_id", ""))
        if mid not in mailbox:
            skipped_ids.append(mid)
            continue
        mailbox[mid] = reverse_delta_to_labels(
            mailbox[mid],
            entry.get("add_labels", []),
            entry.get("remove_labels", []),
        )
        rolled_back += 1
    return {"ok": True, "rolled_back": rolled_back, "skipped_ids": skipped_ids}


def build_core_payload(
    slices: list[list[dict]],
    live_deltas: list[dict],
    scan_complete: bool,
    min_age_days: int = 30,
) -> dict:
    emails = [email for sl in slices for email in sl]
    return {
        "rule_provenance": "zhiyimail.v1",
        "min_age_days": int(min_age_days),
        "scan_complete": bool(scan_complete),
        "unreadable_count": 0,
        "emails": emails,
        "live_deltas": list(live_deltas),
    }


def invoke_rust_core(core_bin: str, payload: dict) -> dict:
    raw_in = json.dumps(payload, ensure_ascii=False)
    try:
        proc = subprocess.run(
            [core_bin],
            input=raw_in,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"core_exec_failed: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"core_nonzero_exit: {proc.returncode}")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"core_invalid_json: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError("core_non_dict_output")
    return data
