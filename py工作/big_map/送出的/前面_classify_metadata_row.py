def _parse_from_addr(from_raw):
    s = (from_raw or "").strip()
    if "<" in s and ">" in s:
        addr = s[s.index("<") + 1 : s.index(">")].strip().lower()
    else:
        addr = s.lower()
    if "@" in addr:
        domain = addr.split("@", 1)[1]
    else:
        domain = ""
    return [addr, domain]


def _dual_prefix(addr):
    local = (addr or "").split("@")[0].lower()
    return local in DUAL_PREFIXES


def _bucket_a(labels, domain):
    if "SPAM" in labels:
        return "SpamFolder"
    if re.search(r'\.gov($|\.)', domain):
        return "FinanceImportant(Gov)"
    if "CATEGORY_SOCIAL" in labels or domain in SOCIAL_DOMAINS:
        return "Social"
    if domain in HR_DOMAINS:
        return "HR"
    return ""


def _bucket_b(labels, domain, has_unsub, subject):
    if re.search(r'bank|cathay|fubon|esunbank|sinopac|yuanta|bok\.com\.tw', domain):
        return "FinanceRelated"
    if domain in DEV_DOMAINS:
        return "SystemDevNotice"
    if has_unsub or "CATEGORY_PROMOTIONS" in labels:
        if re.search(r'優惠|折扣|特賣|sale|% off|promo|deal', subject.lower()):
            return "PromoNewsletter"
        return "ContentNewsletter"
    return ""


def _rough_bucket(labels, domain, has_unsub, subject):
    return _bucket_a(labels, domain) or _bucket_b(labels, domain, has_unsub, subject) or "HumanOrOther"


def _bucket_counts(rows):
    counter = Counter()
    for r in rows:
        counter[r.get("rough_bucket", "") or ""] += 1
    return dict(counter)


def _year_counts(rows):
    counter = Counter()
    for r in rows:
        y = r.get("year", 0)
        if y:
            counter[str(y)] += 1
    return dict(sorted(counter.items()))


def _domain_stats(rows):
    stats = {}
    year_sets = {}
    for r in rows:
        d = r.get("from_domain") or "(unknown)"
        entry = stats.setdefault(d, {"count": 0, "old_2y_count": 0, "years": [], "buckets": {}, "dual": False})
        ys = year_sets.setdefault(d, set())
        entry["count"] += 1
        entry["old_2y_count"] += int(bool(r.get("is_old_2y")))
        b = str(r.get("rough_bucket", ""))
        entry["buckets"][b] = entry["buckets"].get(b, 0) + 1
        entry["dual"] = any([entry["dual"], _dual_prefix(r.get("from_addr", ""))])
        y = r.get("year", 0)
        if y:
            ys.add(y)
    for d in stats:
        stats[d]["years"] = sorted(year_sets[d])
    return stats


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


def build_big_map_summary(rows, target_total, top_n):
    rows = rows or []
    target = int(target_total)
    scanned = len(rows)
    stats = _domain_stats(rows)
    return {
        "mode": "MAP_ONLY",
        "can_generate_cleanup_plan": False,
        "scanned_total": scanned,
        "target_total": target,
        "complete": scanned >= target,
        "bucket_counts": _bucket_counts(rows),
        "year_counts": _year_counts(rows),
        "top_domains": _top_domains(stats, int(top_n), scanned),
    }
