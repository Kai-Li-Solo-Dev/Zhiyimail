def _dual_prefix(addr):
    local = (addr or "").split("@")[0].lower()
    return local in DUAL_PREFIXES


def render_subscriptions_markdown(subs):
    lines = [
        "# ZhiyiMail SUBS",
        "",
        "整域自動封存前，必須先對該網域執行 `zhiyimail check 'from:<domain>'` 確認。",
        "",
        "| From | Domain | Count | Unsub URL | Dual |",
        "| --- | --- | --- | --- | --- |",
    ]
    for s in (subs or []):
        dual = "⚠️" if s.get("dual_purpose_warning") else "-"
        lines.append(f"| {s.get('from_addr','')} | {s.get('from_domain','')} | {s.get('count',0)} | {s.get('unsubscribe_url','')} | {dual} |")
    return "\n".join(lines) + "\n"
