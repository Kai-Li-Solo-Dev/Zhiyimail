import email
import email.header
import email.utils
import html
import re
from datetime import datetime, timezone


def decode_mime_header(raw):
    if raw == "":
        return ""
    parts = email.header.decode_header(raw)
    result = []
    for data, charset in parts:
        if isinstance(data, bytes):
            enc = charset or "utf-8"
            try:
                s = data.decode(enc, errors="replace")
            except LookupError:
                s = data.decode("utf-8", errors="replace")
        else:
            s = data
        result.append(s)
    return "".join(result).strip()


def _split_imap_tokens(s):
    tokens = []
    for m in re.finditer(r'"([^"]*)"|(\S+)', s):
        if m.group(1) is not None:
            tokens.append(m.group(1))
        else:
            tokens.append(m.group(2))
    return tokens


def _normalize_label(raw):
    mapping = {
        "\\Inbox": "INBOX",
        "\\Sent": "SENT",
        "\\Draft": "DRAFT",
        "\\Junk": "SPAM",
        "\\Spam": "SPAM",
        "\\Trash": "TRASH",
        "\\Starred": "STARRED",
    }
    if raw in mapping:
        return mapping[raw]
    return raw.strip('"')


def parse_imap_meta_line(meta_text):
    uid = (re.findall(r'\bUID\s+(\d+)', meta_text) + [""])[0]
    thread_id = (re.findall(r'X-GM-THRID\s+(\d+)', meta_text) + [""])[0]
    flags_str = (re.findall(r'FLAGS\s+\(([^)]*)\)', meta_text) + [""])[0]
    labels_str = (re.findall(r'X-GM-LABELS\s+\(([^)]*)\)', meta_text) + [""])[0]
    labels = list(map(_normalize_label, _split_imap_tokens(labels_str)))
    is_starred = any(["\\Flagged" in flags_str, "STARRED" in labels])
    if all([is_starred, "STARRED" not in labels]):
        labels.append("STARRED")
    return {"uid": uid, "thread_id": thread_id, "labels": labels, "is_starred": is_starred}


def find_special_use_folder(list_lines, special_flag, fallback_ascii):
    target = special_flag.lower()
    for line in list_lines:
        m = re.match(r'\(([^)]*)\)\s+"[^"]*"\s+(.+)$', line)
        if m is not None and target in m.group(1).lower():
            return m.group(2).strip()
    valid = list(filter(lambda n: all([bool(n), n.isascii()]), fallback_ascii))
    if not valid:
        return ""
    name = valid[0]
    return f'"{name}"' if any([" " in name, "[" in name]) else name


def _decode_part(part_text):
    try:
        part = email.message_from_string(part_text)
        payload = part.get_payload(decode=True)
    except Exception:
        return None
    if not payload:
        return None
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def _collect_body_parts(raw_rfc822):
    if not raw_rfc822.strip():
        return [[], [], False]
    msg = email.message_from_string(raw_rfc822)
    buckets = {"text/plain": [], "text/html": []}
    failed = False
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in buckets:
            continue
        text = _decode_part(part.as_string())
        if text is None:
            failed = True
            continue
        buckets[ctype].append(text)
    return [buckets["text/plain"], buckets["text/html"], failed]


def _html_to_plain(html_text):
    text = re.sub(r'<(script|style|noscript)[^>]*>.*?</\1>', '', html_text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    return html.unescape(text)


def _pick_body(plain_parts, html_parts, failed):
    for p in plain_parts:
        if p.strip():
            return [p, failed]
    for h in html_parts:
        text = _html_to_plain(h)
        if text.strip():
            return [text, failed]
    return ["", failed]


def _extract_body(raw_rfc822):
    plain_parts, html_parts, failed = _collect_body_parts(raw_rfc822)
    return _pick_body(plain_parts, html_parts, failed)


def _extract_attachment_exts(raw_rfc822):
    msg = email.message_from_string(raw_rfc822)
    exts = []
    for part in msg.walk():
        fn = part.get_filename()
        if not fn:
            continue
        decoded = decode_mime_header(fn)
        if "." not in decoded:
            continue
        ext = "." + decoded.rsplit(".", 1)[1].lower()
        if ext not in exts:
            exts.append(ext)
    return sorted(exts)


def _parse_auth_status(auth_results):
    if not auth_results:
        return "unknown"
    lower = auth_results.lower()
    if "spf=fail" in lower or "dkim=fail" in lower or "dmarc=fail" in lower:
        return "fail"
    if "=pass" in lower:
        return "pass"
    return "unknown"


def _parse_year_and_age(date_header, now_utc_iso):
    try:
        now = datetime.fromisoformat(now_utc_iso.replace("Z", "+00:00"))
    except ValueError:
        now = datetime.now(timezone.utc)
    if not date_header:
        return [now.year, 0]
    try:
        dt = email.utils.parsedate_to_datetime(date_header)
    except (TypeError, ValueError):
        return [now.year, 0]
    if dt is None:
        return [now.year, 0]
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    age = max(0, (now - dt).days)
    return [dt.year, age]


def _is_safe_unsub_target(s):
    return s.startswith("https://") or s.startswith("mailto:")


def _pick_unsubscribe_url(list_unsub_raw):
    if not list_unsub_raw:
        return ""
    matches = re.findall(r'<([^>]+)>', list_unsub_raw)
    if matches:
        for m in matches:
            target = m.strip()
            if _is_safe_unsub_target(target):
                return target
        return ""
    stripped = list_unsub_raw.strip()
    if _is_safe_unsub_target(stripped):
        return stripped
    return ""


def _is_bulk_auto(raw_rfc822, has_unsub):
    if has_unsub:
        return True
    msg = email.message_from_string(raw_rfc822)
    precedence = (msg.get("Precedence") or "").strip().lower()
    return precedence in ("bulk", "list", "junk")


def _build_core_dict(uid, thread_id, labels, is_starred, from_raw, subject, body_raw, body_failed, attachment_exts, auth_status, year, age_days, user_replied, has_unsub, unsub_url, is_bulk_auto, in_spam):
    return {
        "message_id": f"imap:{uid}",
        "thread_id": thread_id if thread_id else f"imap_t:{uid}",
        "from_raw": from_raw,
        "subject": subject,
        "body_raw": body_raw,
        "labels": labels if labels else ["INBOX"],
        "attachment_exts": attachment_exts,
        "in_spam": in_spam,
        "is_starred": is_starred,
        "user_replied": user_replied,
        "has_list_unsubscribe": has_unsub,
        "is_bulk_auto": is_bulk_auto,
        "auth_status": auth_status,
        "age_days": age_days,
        "parse_error": "",
        "body_extraction_failed": body_failed,
        "year": year,
        "unsubscribe_url": unsub_url,
    }


def parse_rfc822_text_to_core(uid, thread_id, labels, is_starred, raw_rfc822, now_utc_iso, sent_thread_ids, in_spam):
    msg = email.message_from_string(raw_rfc822)
    body_raw, body_failed = _extract_body(raw_rfc822)
    unsub_url = _pick_unsubscribe_url(msg.get("List-Unsubscribe", ""))
    has_unsub = bool(unsub_url)
    year, age_days = _parse_year_and_age(msg.get("Date", ""), now_utc_iso)
    replied = any(["SENT" in labels, all([bool(thread_id), thread_id in sent_thread_ids])])
    return _build_core_dict(uid, thread_id, labels, is_starred, decode_mime_header(msg.get("From", "")), decode_mime_header(msg.get("Subject", "")), body_raw, body_failed, _extract_attachment_exts(raw_rfc822), _parse_auth_status(msg.get("Authentication-Results", "")), year, age_days, replied, has_unsub, unsub_url, _is_bulk_auto(raw_rfc822, has_unsub), in_spam)
