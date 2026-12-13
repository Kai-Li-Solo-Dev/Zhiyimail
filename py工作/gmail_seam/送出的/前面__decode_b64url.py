def _flatten_parts(payload):
    result = [payload]
    for part in payload.get("parts") or []:
        result.extend(_flatten_parts(part))
    return result
