def _dual_prefix(addr):
    local = (addr or "").split("@")[0].lower()
    return local in DUAL_PREFIXES


def _render_top_domains_table(top_domains):
    lines = [
        "| # | Domain | Count | Share% | 2y+ | Bucket | Years | Dual | Check |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, d in enumerate(top_domains, 1):
        years = d.get("year_span", "") or "-"
        dual = "⚠️" if d.get("dual_purpose_sender") else "-"
        q = d.get("drill_down_query", "")
        lines.append(
            f"| {i} | {d.get('domain','')} | {d.get('count',0)} | {d.get('share_pct',0.0)} | {d.get('old_2y_count',0)} | {d.get('rough_bucket','')} | {years} | {dual} | `zhiyimail check '{q}'` |"
        )
    return lines


def build_subscriptions_summary(rows):
    groups = {}
    for r in (rows or []):
        if not r.get("has_list_unsubscribe"):
            continue
        addr = (r.get("from_addr", "") or "").lower()
        url = r.get("unsubscribe_url", "") or ""
        key = (addr, url)
        g = groups.setdefault(key, {"from_addr": addr, "from_domain": r.get("from_domain", "") or "", "count": 0})
        g["count"] += 1
    out = []
    for (addr, url), g in sorted(groups.items(), key=lambda kv: (-kv[1]["count"], kv[0][0], kv[0][1])):
        out.append({
            "from_addr": g["from_addr"],
            "from_domain": g["from_domain"],
            "count": g["count"],
            "dual_purpose_warning": _dual_prefix(g["from_addr"]),
            "unsubscribe_url": url,
            "requires_check_before_auto_archive": True,
        })
    return out
