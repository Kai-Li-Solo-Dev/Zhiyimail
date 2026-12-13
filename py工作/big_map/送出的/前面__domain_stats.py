def _dual_prefix(addr):
    local = (addr or "").split("@")[0].lower()
    return local in DUAL_PREFIXES


def _top_domains(stats, top_n, total):
    items = sorted(stats.items(), key=lambda kv: (-kv[1]["count"], kv[0]))
    out = []
    for domain, s in items[:int(top_n)]:
        buckets = s.get("buckets", {})
        top_bucket = sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if buckets else ""
        share = round(s["count"] * 100.0 / total, 1) if total else 0.0
        ys = s.get("years", [])
        span = "" if not ys else (str(ys[0]) if len(ys) == 1 else f"{ys[0]}-{ys[-1]}")
        out.append({
            "domain": domain,
            "count": s["count"],
            "share_pct": share,
            "old_2y_count": s["old_2y_count"],
            "rough_bucket": top_bucket,
            "year_span": span,
            "dual_purpose_sender": s["dual"],
            "drill_down_query": f"from:{domain}",
            "old_drill_down_query": f"from:{domain} older_than:2y",
        })
    return out
