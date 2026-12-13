import re
from collections import Counter

SOCIAL_DOMAINS = {"facebookmail.com", "linkedin.com", "twitter.com", "instagram.com", "tumblr.com"}
HR_DOMAINS = {"104.com.tw", "1111.com.tw"}
DEV_DOMAINS = {"github.com", "gitlab.com", "pypi.org", "crates.io"}
DUAL_PREFIXES = {"notice", "no-reply", "noreply", "service", "eservice", "info", "support", "automail"}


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
    if re.search(r'(?<!soft)bank|cathay|fubon|esunbank|sinopac|yuanta|bok\.com\.tw', domain):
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


def compute_pending_ids(all_ids, done_ids):
    done = set(done_ids or [])
    seen = set()
    out = []
    for mid in (all_ids or []):
        if mid in done or mid in seen:
            continue
        seen.add(mid)
        out.append(mid)
    return out


def is_domain_scope_complete(query, scan_complete):
    if scan_complete is not True:
        return False
    q = (query or "").lower()
    for kw in ("older_than:", "newer_than:", "before:", "after:"):
        if kw in q:
            return False
    return True


def classify_metadata_row(norm_msg, now_year):
    raw = norm_msg if isinstance(norm_msg, dict) else {}
    vals = {k: ("" if v is None else v) for k, v in raw.items()}
    from_addr, from_domain = _parse_from_addr(vals.get("from_raw", ""))
    subject = vals.get("subject", "")
    labels = vals.get("labels", [])
    try:
        year = int(vals.get("year", 0))
    except (ValueError, TypeError):
        year = 0
    has_unsub = bool(vals.get("has_list_unsubscribe", False))
    is_old = all([year > 0, now_year - year >= 2])
    return {
        "message_id": vals.get("message_id", ""),
        "thread_id": vals.get("thread_id", ""),
        "from_addr": from_addr,
        "from_domain": from_domain,
        "subject": subject,
        "year": year,
        "is_old_2y": is_old,
        "has_list_unsubscribe": has_unsub,
        "unsubscribe_url": vals.get("unsubscribe_url", ""),
        "rough_bucket": _rough_bucket(labels, from_domain, has_unsub, subject),
    }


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


def render_big_map_markdown(big_map):
    bm = big_map or {}
    lines = ["# ZhiyiMail BIG_MAP (MAP_ONLY)", "", f"- Mode: {bm.get('mode', 'MAP_ONLY')}", f"- Progress: {bm.get('scanned_total', 0)}/{bm.get('target_total', 0)} (complete={bm.get('complete', False)})", "", "## Rough Buckets", "| Bucket | Count |", "| --- | --- |"]
    for b, c in sorted(bm.get("bucket_counts", {}).items()):
        lines.append(f"| {b} | {c} |")
    lines.extend(["", "## Top Sender Domains"])
    lines.extend(_render_top_domains_table(bm.get("top_domains", [])))
    lines.extend(["", "## Year Hot Zones", "| Year | Count |", "| --- | --- |"])
    for y, c in bm.get("year_counts", {}).items():
        lines.append(f"| {y} | {c} |")
    return "\n".join(lines) + "\n"


def build_subscriptions_summary(rows):
    groups = {}
    for r in (rows or []):
        if not r.get("has_list_unsubscribe"):
            continue
        addr = str(r.get("from_addr", "")).lower()
        url = str(r.get("unsubscribe_url", ""))
        dom = str(r.get("from_domain", ""))
        entry = groups.setdefault(addr, {"from_addr": addr, "from_domain": dom, "count": 0, "url": ""})
        entry["count"] += 1
        if url:
            entry["url"] = url
    return [{"from_addr": g["from_addr"], "from_domain": g["from_domain"], "count": g["count"], "dual_purpose_warning": _dual_prefix(g["from_addr"]), "unsubscribe_url": g["url"], "requires_check_before_auto_archive": True} for _, g in sorted(groups.items(), key=lambda kv: (-kv[1]["count"], kv[0]))]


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


def render_rescue_markdown(records, origin_folders):
    recs = sorted(records or [], key=lambda r: r.get("message_id", ""))
    of = origin_folders or {}
    review = list(filter(lambda r: r.get("spam_rescue_review") is True, recs))
    phish = list(filter(lambda r: r.get("phishing_suspect") is True, recs))
    confirm = list(filter(lambda r: r.get("channel") == "SpamConfirmTrash", recs))
    lines = ["# ZhiyiMail RESCUE", "", f"- Review: {len(review)}", f"- Phishing: {len(phish)}", f"- ConfirmTrash: {len(confirm)}", "", "## 建議檢查救回（絕不自動加白名單）", ""] + _render_rescue_items(review, of, "review") + ["", "## ⚠️ 疑似假冒釣魚", ""] + _render_rescue_items(phish, of, "phish") + ["", f"## 確認普通垃圾 ({len(confirm)})"]
    return "\n".join(lines) + "\n"
