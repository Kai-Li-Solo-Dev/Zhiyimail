def _render_rescue_items(items, origin_folders, kind):
    out = []
    for r in items:
        mid = r.get("message_id", "")
        src = origin_folders.get(mid, "SPAM")
        if kind == "phish":
            suffix = "auth=fail"
        else:
            suffix = f"rule={r.get('rule_id','')}"
        out.append(f"- [{src}] {r.get('from_addr','')} | {r.get('subject','')} | {suffix}")
    return out
