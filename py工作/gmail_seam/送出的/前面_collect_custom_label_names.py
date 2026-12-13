def make_wal_record(plan_hash, message_id, added, removed, status, error=""):
    VALID = {"PENDING", "APPLIED", "FAILED", "ROLLED_BACK"}
    if status not in VALID:
        raise ValueError(f"invalid status: {status}")
    rec = {"plan_hash": plan_hash, "message_id": message_id, "added": list(added), "removed": list(removed), "status": status}
    if error:
        rec["error"] = error
    return rec
