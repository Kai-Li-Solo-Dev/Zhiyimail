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
