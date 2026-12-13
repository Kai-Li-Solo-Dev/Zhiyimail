import hashlib
import json


def add_record_to_subcluster(bucket, rec):
    out = dict(bucket)
    samples = list(out.get("sample_subjects", []))
    mids = list(out.get("message_ids", []))
    out["count"] = out.get("count", 0) + 1
    kind_map = {
        "Pass": "pass_count",
        "Block": "block_count",
        "Undecided": "undecided_count",
    }
    kind_key = kind_map.get(rec.get("kind", ""))
    if kind_key:
        out[kind_key] = out.get(kind_key, 0) + 1
    subj = str(rec.get("subject", ""))
    if all([bool(subj), subj not in samples, len(samples) < 3]):
        samples.append(subj)
    mids.append(str(rec.get("message_id", "")))
    mids.sort()
    out["sample_subjects"] = samples
    out["message_ids"] = mids
    return out


def build_subclusters(records, target_category):
    groups = {}
    for rec in records:
        cat = str(rec.get("category", ""))
        if all([bool(target_category), cat != target_category]):
            continue
        domain = str(rec.get("from_domain", "")).lower()
        year = int(rec.get("year", 0))
        has_unsub = bool(rec.get("has_list_unsubscribe", False))
        key = (cat, domain, year, has_unsub)
        if key not in groups:
            sid = f"{cat}|{domain}|{year}|unsub={int(has_unsub)}"
            groups[key] = {
                "subcluster_id": sid, "category": cat, "from_domain": domain,
                "year": year, "has_list_unsubscribe": has_unsub, "count": 0,
                "pass_count": 0, "block_count": 0, "undecided_count": 0,
                "sample_subjects": [], "message_ids": [],
            }
        groups[key] = add_record_to_subcluster(groups[key], rec)
    return sorted(
        groups.values(),
        key=lambda x: (-x["count"], x["from_domain"], x["year"], x["subcluster_id"]),
    )


def is_dual_purpose_sender(sender):
    s = "" if sender is None else str(sender).strip().lower()
    if "@" not in s:
        return False
    local = s.split("@", 1)[0]
    generic = {
        "notice", "no-reply", "noreply", "service",
        "eservice", "info", "support", "automail",
    }
    return local in generic


def has_doc_attachment(rec):
    doc_exts = {
        "pdf", "doc", "docx", "xls", "xlsx", "zip",
        "7z", "rar", "csv", "ics", "pem", "key",
    }
    raw = list(rec.get("attachment_exts") or []) + list(rec.get("attachments") or [])
    for item in raw:
        ext = str(item).strip().lower().rsplit(".", 1)[-1]
        if ext in doc_exts:
            return True
    return False


def collect_blocked_domains(domain_stats=None):
    if not domain_stats:
        return []
    domains = set()
    for st in domain_stats:
        d = str(st.get("from_domain", "")).strip().lower()
        if all([bool(d), int(st.get("block_count", 0)) > 0]):
            domains.add(d)
    return sorted(domains)


def collect_card_fields(recs):
    years, subjects, mids, has_doc = [], [], set(), False
    for rec in recs:
        y = int(rec.get("year", 0))
        if y > 0:
            years.append(y)
        has_doc = any([has_doc, has_doc_attachment(rec)])
        subj = str(rec.get("subject", ""))
        if all([bool(subj), subj not in subjects, len(subjects) < 3]):
            subjects.append(subj)
        mid = str(rec.get("message_id", ""))
        if mid:
            mids.add(mid)
    return {
        "years": years,
        "has_doc_attachment": has_doc,
        "sample_subjects": subjects,
        "message_ids": sorted(mids),
    }


def build_decision_card(index, category, sender, recs, blocked_domains):
    t1, t2 = "TIER_1_BATCH_ARCHIVE", "TIER_2_SEMANTIC_SPLIT"
    tier_map = {
        "SocialDigest": t1, "HrMatchingDigest": t1, "ContentNewsletter": t1,
        "HrApplicantReply": t2, "SocialDm": t2, "FinanceRelatedNotice": t2,
    }
    s = str(sender).strip().lower()
    domain = str(recs[0].get("from_domain", "")).strip().lower() if recs else ""
    if all([not domain, "@" in s]):
        domain = s.split("@", 1)[1]
    fields = collect_card_fields(recs)
    years, span = fields["years"], ""
    if years:
        lo, hi = min(years), max(years)
        span = str(years[0]) if lo == hi else f"{lo}-{hi}"
    dual = any([is_dual_purpose_sender(s), domain in blocked_domains])
    return {
        "card_id": f"CARD-{int(index):02d}", "category": str(category),
        "sender": s, "from_domain": domain, "count": len(recs), "year_span": span,
        "has_doc_attachment": fields["has_doc_attachment"],
        "dual_purpose_warning": dual,
        "review_tier": tier_map.get(str(category), "TIER_3_KEEP_OR_INSPECT"),
        "sample_subjects": fields["sample_subjects"],
        "message_ids": fields["message_ids"],
    }


def build_decision_cards(records, domain_stats=None):
    blocked = collect_blocked_domains(domain_stats)
    grouped = {}
    for rec in records:
        if rec.get("kind") != "Undecided":
            continue
        sender = str(rec.get("from_addr", "")).strip().lower()
        if not sender:
            sender = str(rec.get("from_domain", "")).strip().lower()
        key = (str(rec.get("category", "")), sender)
        grouped.setdefault(key, []).append(rec)
    ranks = {
        "SocialDigest": 1, "HrMatchingDigest": 1, "ContentNewsletter": 1,
        "HrApplicantReply": 2, "SocialDm": 2, "FinanceRelatedNotice": 2,
    }
    ordered = sorted(
        grouped.items(),
        key=lambda kv: (ranks.get(kv[0][0], 3), -len(kv[1]), kv[0][0], kv[0][1]),
    )
    return [
        build_decision_card(idx, cat, snd, recs, blocked)
        for idx, ((cat, snd), recs) in enumerate(ordered, 1)
    ]


def is_clean_target_str(url):
    if not all([isinstance(url, str), bool(url)]):
        return False
    return all(ord(ch) > 32 and ord(ch) != 127 for ch in url)


def is_valid_host(host):
    if any([not host, "@" in host]):
        return False
    parts = host.split(".")
    return all([len(parts) >= 2, all(parts)])


def validate_mailto_target(rest):
    addr = rest.split("?", 1)[0]
    if addr.count("@") != 1:
        return False
    local, domain = addr.split("@", 1)
    return all([bool(local), is_valid_host(domain)])


def validate_unsubscribe_target(url):
    if not is_clean_target_str(url):
        return False
    if url.startswith("https://"):
        host = url[8:]
        for sep in ("/", "?", "#", ":"):
            host = host.split(sep, 1)[0]
        return is_valid_host(host)
    if url.startswith("mailto:"):
        return validate_mailto_target(url[7:])
    return False


def collect_unsubscribe_targets(records):
    groups = {}
    ok = ("Pass", "PromoMarketing", False, "pass")
    for rec in records:
        url = rec.get("unsubscribe_url", "")
        meta = (
            rec.get("kind"), rec.get("channel"),
            bool(rec.get("in_spam", False)), rec.get("auth_status"),
        )
        if any([meta != ok, not validate_unsubscribe_target(url)]):
            continue
        domain = str(rec.get("from_domain", "")).lower()
        init = {
            "from_domain": domain, "unsubscribe_url": url,
            "message_count": 0, "sample_message_ids": [],
        }
        entry = groups.setdefault((domain, url), init)
        entry["message_count"] += 1
        mid = str(rec.get("message_id", ""))
        if mid not in entry["sample_message_ids"]:
            entry["sample_message_ids"] = (entry["sample_message_ids"] + [mid])[:5]
    return sorted(
        groups.values(),
        key=lambda x: (-x["message_count"], x["from_domain"], x["unsubscribe_url"]),
    )


def collect_generic_sender_domains(records=None):
    if not records:
        return []
    domains = set()
    for rec in records:
        sender = str(rec.get("from_addr", "")).strip().lower()
        if all([rec.get("kind") == "Pass", is_dual_purpose_sender(sender)]):
            d = str(rec.get("from_domain", "")).strip().lower()
            domains.add(d if d else sender.split("@", 1)[1])
    return sorted(domains)


def collect_auto_archive_filters(
    stage, scan_complete, domain_stats, min_pass_count, records=None
):
    if any([stage != "Finalized", scan_complete is not True]):
        return []
    shared = {
        "gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com",
        "icloud.com", "proton.me", "protonmail.com", "substack.com", "sendgrid.net",
        "mailchimp.com", "amazonses.com", "mailgun.org", "postmarkapp.com",
        "constantcontact.com",
    }
    generic, out = set(collect_generic_sender_domains(records)), []
    for st in domain_stats:
        domain = str(st.get("from_domain", "")).lower()
        if all([
            bool(domain), domain not in shared, domain not in generic,
            st.get("block_count") == 0, st.get("undecided_count") == 0,
            st.get("in_spam") == 0, st.get("auth_all_pass") is True,
            "pass_count" in st, st.get("pass_count", -1) >= min_pass_count,
        ]):
            out.append({"from_domain": domain, "pass_count": int(st["pass_count"]),
                        "block_count": 0, "undecided_count": 0})
    return sorted(out, key=lambda x: (-x["pass_count"], x["from_domain"]))


def build_hygiene_recommendations(
    stage, scan_complete, records, domain_stats, min_pass_count=2
):
    unsub = collect_unsubscribe_targets(records)
    filters = collect_auto_archive_filters(
        stage, scan_complete, domain_stats, min_pass_count, records
    )
    rescue = [
        {
            "message_id": str(r.get("message_id", "")),
            "from_addr": str(r.get("from_addr", "")),
            "from_domain": str(r.get("from_domain", "")).lower(),
            "subject": str(r.get("subject", "")),
            "auth_status": str(r.get("auth_status", "")),
            "rule_id": str(r.get("rule_id", "")),
            "matched_context": str(r.get("matched_context", "")),
            "auto_allowlist": False,
        }
        for r in records if r.get("spam_rescue_review") is True
    ]
    rescue.sort(key=lambda x: x["message_id"])
    return {"unsubscribe_targets": unsub, "auto_archive_domain_filters": filters,
            "spam_rescue_candidates": rescue}


def compute_plan_hash(operations):
    payload = json.dumps(
        operations, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record_to_delta_op(rec, approved_ids=None):
    kind = rec.get("kind", "")
    mid = str(rec.get("message_id", ""))
    approved = approved_ids or []
    if any([kind == "Block", not mid]):
        return None
    if all([kind != "Pass", mid not in approved]):
        return None
    label_map = {"SpamConfirmTrash": (["Zhiyi-SpamTrash"], ["SPAM"])}
    add_labels, remove_labels = label_map.get(
        rec.get("channel"), (["Zhiyi-ToDelete"], ["INBOX"])
    )
    return {
        "op_type": "delta_labels",
        "message_id": mid,
        "add_labels": add_labels,
        "remove_labels": remove_labels,
    }


def build_cleanup_plan(stage, scan_complete, records, approved_ids=None):
    if any([stage != "Finalized", scan_complete is not True]):
        return {
            "status": "STAGED_ONLY",
            "plan_hash": "",
            "operation_count": 0,
            "operations": [],
        }
    ops_by_id = {}
    for rec in records:
        op = record_to_delta_op(rec, approved_ids)
        if op is not None:
            ops_by_id.setdefault(op["message_id"], op)
    operations = sorted(ops_by_id.values(), key=lambda x: x["message_id"])
    return {
        "status": "READY",
        "plan_hash": compute_plan_hash(operations),
        "operation_count": len(operations),
        "operations": operations,
    }


def verify_plan_hash(plan):
    if not isinstance(plan, dict):
        return False
    plan_hash = plan.get("plan_hash")
    ops = plan.get("operations")
    if not all([
        plan.get("status") == "READY",
        isinstance(plan_hash, str),
        bool(plan_hash),
        isinstance(ops, list),
    ]):
        return False
    return compute_plan_hash(ops) == plan_hash
