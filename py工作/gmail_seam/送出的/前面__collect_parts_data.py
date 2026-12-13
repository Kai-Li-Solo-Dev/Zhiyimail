def _decode_b64url(data):
    padding = (-len(data)) % 4
    padded = (data + "=" * padding).replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(padded, validate=True).decode("utf-8", errors="replace")
    except Exception as exc:
        raise ValueError(str(exc)) from exc
