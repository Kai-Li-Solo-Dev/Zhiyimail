from datetime import date, timedelta
import re


def detect_imap_capabilities(cap_text):
    tokens = set(cap_text.upper().split())
    has_gm_ext = "X-GM-EXT-1" in tokens
    has_uidplus = "UIDPLUS" in tokens
    if has_gm_ext:
        provider_mode = "gmail_ext"
    elif has_uidplus:
        provider_mode = "standard_uidplus"
    else:
        provider_mode = "standard_basic"
    return {
        "has_gm_ext": has_gm_ext,
        "has_uidplus": has_uidplus,
        "provider_mode": provider_mode,
    }


def extract_gm_msgid(meta_text):
    m = re.search(r"\bX-GM-MSGID\s+(\d+)\b", meta_text, flags=re.IGNORECASE)
    if m is not None:
        return m.group(1)
    return ""


def parse_copyuid_response(resp_texts):
    for text in resp_texts:
        m = re.search(
            r"\[COPYUID\s+(\d+)\s+(\d+)\s+(\d+)\]",
            text,
            flags=re.IGNORECASE,
        )
        if m is not None:
            return {
                "ok": True,
                "uidvalidity": m.group(1),
                "src_uid": m.group(2),
                "dst_uid": m.group(3),
            }
    return {"ok": False, "uidvalidity": "", "src_uid": "", "dst_uid": ""}


def _split_query_terms(query):
    if query.count('"') % 2 != 0:
        return [False, []]
    raw_terms = re.findall(r'(?:[^\s"]+|"[^"]*")+', query)
    terms = [t.replace('"', "") for t in raw_terms]
    return [True, terms]


def _parse_relative_days(amount_str):
    m = re.fullmatch(r"(\d+)([dDyY])", amount_str)
    if m is None:
        return 0
    amount = int(m.group(1))
    if amount <= 0:
        return 0
    if m.group(2).lower() == "y":
        return amount * 365
    return amount


def _compute_imap_date(today_iso, amount_str):
    months = (
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    )
    days = _parse_relative_days(amount_str)
    if not all([days > 0, bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", today_iso))]):
        return ""
    try:
        target = date.fromisoformat(today_iso) - timedelta(days=days)
    except (ValueError, OverflowError):
        return ""
    return f"{target.day:02d}-{months[target.month - 1]}-{target.year:04d}"


def _translate_one_term(term, today_iso):
    text_ops = {"from": "FROM", "subject": "SUBJECT"}
    date_ops = {"older_than": "BEFORE", "newer_than": "SINCE"}
    key, sep, val = term.partition(":")
    key_low, val_clean = key.lower(), val.strip()
    if not all([sep, val_clean]):
        return [False, [], f"unsupported_standard_imap_query:{term}"]
    if key_low in text_ops:
        escaped = val_clean.replace("\\", "\\\\").replace('"', '\\"')
        return [True, [text_ops[key_low], f'"{escaped}"'], ""]
    if key_low in date_ops:
        imap_date = _compute_imap_date(today_iso, val_clean)
        if imap_date:
            return [True, [date_ops[key_low], imap_date], ""]
    return [False, [], f"unsupported_standard_imap_query:{term}"]


def _translate_standard_terms(cleaned, today_iso):
    split_ok, terms = _split_query_terms(cleaned)
    if not split_ok:
        return {
            "ok": False,
            "mode": "error",
            "tokens": [],
            "error": "unsupported_standard_imap_query:unclosed_quote",
        }
    tokens = []
    for term in terms:
        ok, part, err = _translate_one_term(term, today_iso)
        if not ok:
            return {"ok": False, "mode": "error", "tokens": [], "error": err}
        tokens.extend(part)
    return {"ok": True, "mode": "standard", "tokens": tokens, "error": ""}


def translate_imap_search(query, provider_mode, today_iso):
    cleaned = query.strip()
    if cleaned.lower() in ("", "all", "in:inbox"):
        return {"ok": True, "mode": "all", "tokens": ["ALL"], "error": ""}
    if provider_mode == "gmail_ext":
        escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
        return {
            "ok": True,
            "mode": "gm_raw",
            "tokens": ["X-GM-RAW", f'"{escaped}"'],
            "error": "",
        }
    return _translate_standard_terms(cleaned, today_iso)


def plan_imap_apply_guard(provider_mode):
    if provider_mode in ("gmail_ext", "standard_uidplus"):
        return {"allowed": True, "reason": ""}
    return {"allowed": False, "reason": "server_lacks_uidplus_or_gm_ext"}


def build_imap_wal_ref(provider_mode, inbox_uid, gm_msgid, copyuid):
    if all([provider_mode == "gmail_ext", isinstance(gm_msgid, str), bool(re.fullmatch(r"[0-9]+", str(gm_msgid)))]):
        return f"gm:{gm_msgid}"
    if provider_mode != "standard_uidplus":
        return ""
    data = copyuid if isinstance(copyuid, dict) else {}
    uv, src, dst = data.get("uidvalidity", ""), data.get("src_uid", ""), data.get("dst_uid", "")
    types_ok = all([data.get("ok") is True, isinstance(inbox_uid, str), isinstance(uv, str), isinstance(src, str), isinstance(dst, str)])
    digits_ok = all([bool(re.fullmatch(r"[0-9]+", str(inbox_uid))), bool(re.fullmatch(r"[0-9]+", str(uv))), bool(re.fullmatch(r"[0-9]+", str(src))), bool(re.fullmatch(r"[0-9]+", str(dst)))])
    if all([types_ok, digits_ok, src == inbox_uid]):
        return f"uidplus:{uv}:{dst}"
    return ""


def parse_imap_wal_ref(ref_str):
    m_gm = re.fullmatch(r"gm:([0-9]+)", ref_str)
    if m_gm is not None:
        return {
            "kind": "gmail_msgid",
            "gm_msgid": m_gm.group(1),
            "uidvalidity": "",
            "dst_uid": "",
        }
    m_up = re.fullmatch(r"uidplus:([0-9]+):([0-9]+)", ref_str)
    if m_up is not None:
        return {
            "kind": "uidplus",
            "gm_msgid": "",
            "uidvalidity": m_up.group(1),
            "dst_uid": m_up.group(2),
        }
    return {"kind": "invalid", "gm_msgid": "", "uidvalidity": "", "dst_uid": ""}
