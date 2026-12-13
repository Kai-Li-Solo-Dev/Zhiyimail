import re
import html
import base64
import json
import email.utils
from datetime import datetime, timezone

SYSTEM_LABELS = {
    "INBOX", "SPAM", "TRASH", "UNREAD", "STARRED", "IMPORTANT",
    "SENT", "DRAFT", "CATEGORY_PERSONAL", "CATEGORY_SOCIAL",
    "CATEGORY_PROMOTIONS", "CATEGORY_UPDATES", "CATEGORY_FORUMS",
}


def html_to_plain_text(html_text):
    if not html_text or not html_text.strip():
        return ""
    html_text = re.sub(r'<(script|style|noscript)\b[^>]*>.*?</\1\s*>', '', html_text, flags=re.IGNORECASE | re.DOTALL)
    html_text = re.sub(r'</?(?:br|p|div|li|tr|h[1-6])\b[^>]*>', '\n', html_text, flags=re.IGNORECASE)
    html_text = re.sub(r'<[^>]+>', '', html_text)
    html_text = html.unescape(html_text)
    return html_text


def _decode_b64url(data):
    padding = (-len(data)) % 4
    padded = (data + "=" * padding).replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(padded, validate=True).decode("utf-8", errors="replace")
    except Exception as exc:
        raise ValueError(str(exc)) from exc


def _flatten_parts(payload):
    result = [payload]
    for part in payload.get("parts") or []:
        result.extend(_flatten_parts(part))
    return result


def _collect_parts_data(parts):
    exts = set()
    buckets = {"text/plain": [], "text/html": []}
    failed = False
    for part in parts:
        fn = str(part.get("filename", ""))
        if "." in fn:
            exts.add("." + fn.rsplit(".", 1)[1].lower())
        bucket = buckets.get(part.get("mimeType", ""))
        body = part.get("body") or {}
        data = body.get("data", "")
        if all([bucket is not None, bool(data)]):
            try:
                bucket.append(_decode_b64url(data))
            except Exception:
                failed = True
    return [sorted(exts), buckets["text/plain"], buckets["text/html"], failed]


def extract_body_and_attachments(payload):
    exts, plain, htmls, failed = _collect_parts_data(_flatten_parts(payload))
    plain = list(filter(None, plain))
    htmls = list(filter(None, htmls))
    body = "\n".join(plain) if plain else "\n".join(map(html_to_plain_text, htmls))
    return [body, exts, failed]


def _is_safe_unsub_target(s):
    if not all([bool(s), not any(map(str.isspace, s)), min(map(ord, s), default=0) >= 32]):
        return False
    if s.startswith("https://"):
        return "." in s[8:].split("/")[0].split("?")[0]
    if s.startswith("mailto:"):
        addr = s[7:].split("?")[0]
        return all([addr.count("@") == 1, "." in addr.split("@")[-1]])
    return False


def pick_unsubscribe_url(list_unsubscribe_raw):
    if not list_unsubscribe_raw:
        return ""
    candidates = re.findall(r'<([^>]*)>', list_unsubscribe_raw)
    if candidates:
        for c in candidates:
            if _is_safe_unsub_target(c):
                return c
        return candidates[0]
    return list_unsubscribe_raw.strip()


def _get_headers(msg):
    headers = {}
    for h in (msg.get("payload") or {}).get("headers") or []:
        name = (h.get("name") or "").lower()
        headers[name] = h.get("value") or ""
    return headers


def _parse_auth_status(auth_results):
    if not auth_results:
        return "unknown"
    lower = auth_results.lower()
    if "spf=fail" in lower or "dkim=fail" in lower or "dmarc=fail" in lower:
        return "fail"
    if "=pass" in lower:
        return "pass"
    return "unknown"


def _parse_date_header(headers):
    date_hdr = headers.get("date", "")
    if not date_hdr:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(date_hdr)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _parse_year_and_age(msg, now_utc_iso):
    now = datetime.fromisoformat(now_utc_iso.replace("Z", "+00:00"))
    dt = None
    internal = msg.get("internalDate")
    if internal:
        try:
            dt = datetime.fromtimestamp(int(internal) / 1000, tz=timezone.utc)
        except Exception:
            dt = None
    if dt is None:
        iso = _parse_date_header(_get_headers(msg))
        if iso is not None:
            dt = datetime.fromisoformat(iso)
    if dt is None:
        return [now.year, 0]
    return [dt.year, max(0, (now - dt).days)]


def _normalize_flags(msg, headers, labels, thread_id, sent_thread_ids):
    unsub_raw = headers.get("list-unsubscribe", "")
    sent_set = set(sent_thread_ids)
    precedence = headers.get("precedence", "").lower()
    return {
        "in_spam": "SPAM" in labels,
        "is_starred": "STARRED" in labels,
        "user_replied": ("SENT" in labels) or (bool(thread_id) and thread_id in sent_set),
        "has_list_unsubscribe": bool(unsub_raw),
        "is_bulk_auto": bool(unsub_raw) or "list-id" in headers or precedence in ("bulk", "list", "junk"),
        "auth_status": _parse_auth_status(headers.get("authentication-results", "")),
        "unsubscribe_url": pick_unsubscribe_url(unsub_raw),
    }


def normalize_gmail_message(msg, now_utc_iso, sent_thread_ids):
    headers = _get_headers(msg)
    labels = msg.get("labelIds") or []
    thread_id = msg.get("threadId", "")
    body, exts, failed = extract_body_and_attachments(msg.get("payload") or {})
    if not body and not failed:
        body = msg.get("snippet", "") or ""
    year, age_days = _parse_year_and_age(msg, now_utc_iso)
    out = {
        "message_id": msg.get("id", ""),
        "thread_id": thread_id,
        "from_raw": headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "body_raw": body,
        "labels": labels,
        "attachment_exts": exts,
        "age_days": age_days,
        "parse_error": False,
        "body_extraction_failed": failed,
        "year": year,
    }
    out.update(_normalize_flags(msg, headers, labels, thread_id, sent_thread_ids))
    return out


def collect_custom_label_names(operations):
    names = set()
    for op in operations:
        labels = (op.get("add_labels") or []) + (op.get("remove_labels") or [])
        names.update(set(labels) - SYSTEM_LABELS)
    return sorted(names)


def make_wal_record(plan_hash, message_id, added, removed, status, error=""):
    VALID = {"PENDING", "APPLIED", "FAILED", "ROLLED_BACK"}
    if status not in VALID:
        raise ValueError(f"invalid status: {status}")
    rec = {"plan_hash": plan_hash, "message_id": message_id, "added": list(added), "removed": list(removed), "status": status}
    if error:
        rec["error"] = error
    return rec


def compute_rollback_actions(wal_lines):
    records = list(map(json.loads, filter(str.strip, wal_lines)))
    seen, actions = set(), []
    for rec in reversed(records):
        mid = rec.get("message_id")
        if mid in seen:
            continue
        seen.add(mid)
        if rec.get("status") in ("APPLIED", "PENDING"):
            actions.append({"message_id": mid, "add_labels": list(rec.get("removed") or []), "remove_labels": list(rec.get("added") or [])})
    return actions
