def _is_safe_unsub_target(s):
    if not s:
        return False
    if any(ch.isspace() or ord(ch) < 32 for ch in s):
        return False
    if s.startswith("https://"):
        host = s[8:].split("/")[0].split("?")[0]
        return "." in host
    if s.startswith("mailto:"):
        addr = s[7:].split("?")[0]
        if addr.count("@") != 1:
            return False
        return "." in addr.split("@")[1]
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


def _parse_auth_status(auth_results):
    if not auth_results:
        return "unknown"
    lower = auth_results.lower()
    if "spf=fail" in lower or "dkim=fail" in lower or "dmarc=fail" in lower:
        return "fail"
    if "=pass" in lower:
        return "pass"
    return "unknown"
