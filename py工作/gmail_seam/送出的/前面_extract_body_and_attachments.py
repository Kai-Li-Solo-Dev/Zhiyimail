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
