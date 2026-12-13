#!/usr/bin/env python3
"""End-to-end acceptance runner for zhiyimail v0.1.0 (all 7 Zhiyi units + zhiyimail-core binary)."""

import base64
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "py工作" / "big_map"))
sys.path.insert(0, str(ROOT / "py工作" / "gmail_seam"))
sys.path.insert(0, str(ROOT / "py工作" / "hygiene_rules"))
sys.path.insert(0, str(ROOT / "py工作" / "imap_seam"))
sys.path.insert(0, str(ROOT / "py工作" / "mail_shell"))

import big_map as bm  # noqa: E402
import gmail_seam as gs  # noqa: E402
import hygiene_rules as hr  # noqa: E402
import imap_seam as is_  # noqa: E402
import mail_shell as ms  # noqa: E402

CORE_BIN = str((ROOT / "target" / "release" / "zhiyimail-core").resolve())


def to_core_email(raw: dict) -> dict:
    labels = list(raw.get("labels", []))
    in_spam = bool(raw.get("in_spam", "SPAM" in labels))
    from_raw = raw.get("from_raw") or raw.get("from_addr") or raw.get("from") or ""
    body_raw = raw.get("body_raw") or raw.get("body") or raw.get("body_text") or ""
    date_str = str(raw.get("date", "2024-01-01"))
    year = int(raw.get("year", date_str[:4] if date_str[:4].isdigit() else 2024))
    unsub_raw = raw.get("unsubscribe_url") or raw.get("list_unsubscribe") or ""
    if unsub_raw.startswith("<") and unsub_raw.endswith(">"):
        unsub_raw = unsub_raw[1:-1]
    return {
        "message_id": raw["message_id"],
        "thread_id": raw.get("thread_id", ""),
        "from_raw": from_raw,
        "subject": raw.get("subject", ""),
        "body_raw": body_raw,
        "labels": labels,
        "attachment_exts": raw.get("attachment_exts", raw.get("attachments", [])),
        "in_spam": in_spam,
        "is_starred": bool(raw.get("is_starred", False)),
        "user_replied": bool(raw.get("user_replied", False)),
        "has_list_unsubscribe": bool(raw.get("has_list_unsubscribe", False)),
        "is_bulk_auto": bool(raw.get("is_bulk_auto", False)),
        "auth_status": raw.get("auth_status", "pass"),
        "age_days": int(raw.get("age_days", 400)),
        "parse_error": bool(raw.get("parse_error", False)),
        "body_extraction_failed": bool(raw.get("body_extraction_failed", False)),
        "year": year,
        "unsubscribe_url": unsub_raw,
    }


V1_1_REAL_CASES = [
    {
        "message_id": "v11_gh_rec", "thread_id": "v11_gh_rec",
        "from_raw": "GitHub <noreply@github.com>",
        "subject": "[GitHub] Please download your two-factor recovery codes",
        "body_raw": "Download your recovery codes safely.",
        "labels": ["INBOX", "CATEGORY_UPDATES"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 400, "year": 2025, "unsubscribe_url": "",
    },
    {
        "message_id": "v11_esta_otp", "thread_id": "v11_esta_otp",
        "from_raw": "ESTA <No-reply-esta1@cbp.dhs.gov>",
        "subject": "Validate Email Address with 4 Digit Code",
        "body_raw": "Enter this 4 digit code. Expire in 25 minutes.",
        "labels": ["INBOX", "CATEGORY_UPDATES"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": False, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 400, "year": 2025, "unsubscribe_url": "",
    },
    {
        "message_id": "v11_cathay_tx", "thread_id": "v11_cathay_tx",
        "from_raw": "國泰世華 <service@pxbillrc01.cathaybk.com.tw>",
        "subject": "國泰世華銀行消費彙整通知",
        "body_raw": "信用卡消費授權紀錄 NT$65。",
        "labels": ["INBOX", "CATEGORY_UPDATES"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "pass",
        "age_days": 400, "year": 2025, "unsubscribe_url": "",
    },
    {
        "message_id": "v11_f1_nl", "thread_id": "v11_f1_nl",
        "from_raw": "Formula 1 <newsletter@fans.formula1.com>",
        "subject": "Kaiteng, cancel your plans...",
        "body_raw": "Quali report and race highlights.",
        "labels": ["INBOX", "CATEGORY_PROMOTIONS"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 1800, "year": 2021, "unsubscribe_url": "https://formula1.com/unsub",
    },
    {
        "message_id": "v11_fb_dm", "thread_id": "v11_fb_dm",
        "from_raw": "Facebook <messages@facebookmail.com>",
        "subject": "Wen Tsai 傳送了一則訊息給你",
        "body_raw": "Wen Tsai 傳送了一則訊息給你。",
        "labels": ["INBOX", "CATEGORY_SOCIAL"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 400, "year": 2025, "unsubscribe_url": "https://facebook.com/unsub",
    },
    {
        "message_id": "v11_fb_grp", "thread_id": "v11_fb_grp",
        "from_raw": "Facebook <groupupdates@facebookmail.com>",
        "subject": "你已加入社團",
        "body_raw": "你已成為社團成員。",
        "labels": ["INBOX", "CATEGORY_SOCIAL"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 400, "year": 2025, "unsubscribe_url": "https://facebook.com/unsub",
    },
    {
        "message_id": "v11_ruten_promo", "thread_id": "v11_ruten_promo",
        "from_raw": "露天拍賣 <notice@rutenmail.com.tw>",
        "subject": "美國ebay送您限量折扣碼!現折$3500",
        "body_raw": "限時折扣碼，取消訂閱。",
        "labels": ["INBOX", "CATEGORY_UPDATES"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 1800, "year": 2021, "unsubscribe_url": "https://ruten.com.tw/unsub",
    },
    {
        "message_id": "v11_ruten_promo2", "thread_id": "v11_ruten_promo2",
        "from_raw": "露天拍賣 <notice@rutenmail.com.tw>",
        "subject": "週末限時特價折扣碼",
        "body_raw": "限時折扣碼，取消訂閱。",
        "labels": ["INBOX", "CATEGORY_UPDATES"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 1800, "year": 2021, "unsubscribe_url": "https://ruten.com.tw/unsub",
    },
    {
        "message_id": "v11_pure_promo1", "thread_id": "v11_pure_promo1",
        "from_raw": "Brand Deals <deals@purepromo.example.com>",
        "subject": "週末限時優惠 50% off",
        "body_raw": "全館特惠中。",
        "labels": ["INBOX", "CATEGORY_PROMOTIONS"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 400, "year": 2025, "unsubscribe_url": "https://purepromo.example.com/unsub",
    },
    {
        "message_id": "v11_pure_promo2", "thread_id": "v11_pure_promo2",
        "from_raw": "Brand Deals <deals@purepromo.example.com>",
        "subject": "年中特惠折扣開跑",
        "body_raw": "限時折扣。",
        "labels": ["INBOX", "CATEGORY_PROMOTIONS"], "attachment_exts": [],
        "in_spam": False, "is_starred": False, "user_replied": False,
        "has_list_unsubscribe": True, "is_bulk_auto": True, "auth_status": "pass",
        "age_days": 400, "year": 2025, "unsubscribe_url": "https://purepromo.example.com/unsub",
    },
]


def _b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("ascii")


def _raw_gmail(mid: str, tid: str, from_hdr: str, subject: str, labels: list[str], payload: dict, snippet: str = "", unsub: str = "<https://unsub.shop.example.com/optout>") -> dict:
    hdrs = [
        {"name": "From", "value": from_hdr},
        {"name": "Subject", "value": subject},
        {"name": "Authentication-Results", "value": "mx.google.com; spf=pass; dkim=pass; dmarc=pass"},
    ]
    if unsub:
        hdrs.append({"name": "List-Unsubscribe", "value": unsub})
    p = dict(payload)
    p["headers"] = hdrs
    return {"id": mid, "threadId": tid, "labelIds": labels, "internalDate": "1717200000000", "snippet": snippet, "payload": p}


def _run_core_fixture_checks() -> tuple[dict[str, bool], dict]:
    sample_path = ROOT / "prototype" / "sample_inbox.jsonl"
    raw_samples = [json.loads(line) for line in sample_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    core_emails = [to_core_email(e) for e in raw_samples] + [to_core_email(e) for e in V1_1_REAL_CASES]
    mid = len(core_emails) // 2
    slice1, slice2 = core_emails[:mid], core_emails[mid:]

    t0 = time.perf_counter()
    res_partial = ms.invoke_rust_core(CORE_BIN, ms.build_core_payload([slice1], [], False, 30))
    rec_partial = hr.build_hygiene_recommendations(res_partial["stage"], res_partial["scan_complete"], res_partial["records"], res_partial["domain_stats"])
    plan_partial = hr.build_cleanup_plan(res_partial["stage"], res_partial["scan_complete"], res_partial["records"], [])
    exec_partial = ms.execute_delta_plan({"m001": ["INBOX", "CATEGORY_PROMOTIONS"]}, plan_partial, False)

    res_full = ms.invoke_rust_core(CORE_BIN, ms.build_core_payload([slice1, slice2], [], True, 30))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    by_id = {r["message_id"]: r for r in res_full["records"]}
    rec_full = hr.build_hygiene_recommendations(res_full["stage"], res_full["scan_complete"], res_full["records"], res_full["domain_stats"])
    cards = hr.build_decision_cards(res_full["records"], res_full["domain_stats"])
    card_by_sender = {(c["category"], c["sender"]): c for c in cards}

    approved_ids = ["v11_fb_grp", "v11_f1_nl", "v11_gh_rec", "v11_esta_otp"]
    plan_full = hr.build_cleanup_plan(res_full["stage"], res_full["scan_complete"], res_full["records"], approved_ids)
    op_ids = {op["message_id"] for op in plan_full["operations"]}
    assert hr.verify_plan_hash(plan_full) and ms.verify_plan_ready(plan_full)

    mailbox = {e["message_id"]: list(e["labels"]) for e in core_emails}
    dry = ms.execute_delta_plan(mailbox, plan_full, True)
    assert dry["ok"] and dry["dry_run"] and "INBOX" in mailbox["m001"]
    applied = ms.execute_delta_plan(mailbox, plan_full, False)
    assert applied["ok"] and "Zhiyi-ToDelete" in mailbox["m001"]
    mailbox["m001"].extend(["STARRED", "Tax-2025"])
    rb = ms.rollback_from_wal(mailbox, applied["wal_entries"])
    auto_domains = [d["from_domain"] for d in rec_full["auto_archive_domain_filters"]]

    checks = {
        "m001_promo_pass": by_id["m001"]["kind"] == "Pass" and by_id["m001"]["channel"] == "PromoMarketing",
        "m024_airline_unsubscribe_undecided": by_id["m024"]["kind"] == "Undecided",
        "m017a_cross_slice_reconciled_block": by_id["m017a"]["kind"] == "Block" and by_id["m017a"]["reconciled_from"] == "Pass",
        "m005_spam_bank_rescue_review": by_id["m005"]["kind"] == "Block" and by_id["m005"]["spam_rescue_review"],
        "m015_spam_auth_fail_phishing": by_id["m015"]["kind"] == "Undecided" and by_id["m015"]["phishing_suspect"],
        "m022_github_notice_not_auto_pass": by_id["m022"]["kind"] == "Undecided" and by_id["m022"]["category"] == "SystemDevNotice",
        "m007_expired_otp_pass": by_id["m007"]["kind"] == "Pass" and by_id["m007"]["channel"] == "ExpiredOtp",
        "v11_plural_recovery_codes_block": by_id["v11_gh_rec"]["kind"] == "Block",
        "v11_gov_domain_absolute_block": by_id["v11_esta_otp"]["kind"] == "Block" and by_id["v11_esta_otp"]["rule_id"] == "hard.gov_domain",
        "v11_tw_bank_charge_block": by_id["v11_cathay_tx"]["kind"] == "Block",
        "v11_no_blind_promo_tab_pass": by_id["v11_f1_nl"]["kind"] == "Undecided" and by_id["v11_f1_nl"]["category"] == "ContentNewsletter",
        "v11_social_dm_vs_digest_cards": (
            ("SocialDm", "messages@facebookmail.com") in card_by_sender
            and card_by_sender[("SocialDm", "messages@facebookmail.com")]["review_tier"] == "TIER_2_SEMANTIC_SPLIT"
            and ("SocialDigest", "groupupdates@facebookmail.com") in card_by_sender
            and card_by_sender[("SocialDigest", "groupupdates@facebookmail.com")]["review_tier"] == "TIER_1_BATCH_ARCHIVE"
        ),
        "v11_dual_purpose_sender_guard": "purepromo.example.com" in auto_domains and "rutenmail.com.tw" not in auto_domains,
        "v11_zero_block_overlap_human_merge": "v11_fb_grp" in op_ids and "v11_f1_nl" in op_ids and "v11_gh_rec" not in op_ids and "v11_esta_otp" not in op_ids,
        "partial_slice_blocks_domain_filters": res_partial["stage"] == "Staged" and rec_partial["auto_archive_domain_filters"] == [] and plan_partial["status"] == "STAGED_ONLY" and exec_partial["ok"] is False,
        "delta_rollback_preserves_user_labels": rb["ok"] and "INBOX" in mailbox["m001"] and "Zhiyi-ToDelete" not in mailbox["m001"] and "STARRED" in mailbox["m001"] and "Tax-2025" in mailbox["m001"],
    }
    return checks, {"core_count": len(core_emails), "elapsed_ms": elapsed_ms, "cards": cards, "rec_full": rec_full, "auto_domains": auto_domains, "plan_full": plan_full}


def _run_v12_seam_checks() -> tuple[dict[str, bool], list[dict], dict]:
    html_invoice = (
        "<html><head><style>.x{color:red}</style></head><body>"
        "<div>限時優惠活動感謝參與</div>"
        + ("<p>活動詳情說明段落。</p>" * 25)
        + "<p>本次消費已開立電子發票，實際支付 NT$ 1,280 刷卡消費成功。</p>"
        "</body></html>"
    )
    huge_text = ("限時特賣全館折扣！\n" * 4000) + "\n附註：年度報稅憑證與合約條款。"
    seam_raw_msgs = [
        _raw_gmail("g001_html_invoice", "gt1", "Shop <promo@mall.example.com>", "限時優惠！會員好禮", ["INBOX", "CATEGORY_PROMOTIONS"], {"mimeType": "text/html", "body": {"data": _b64(html_invoice)}}, snippet="限時優惠活動感謝參與..."),
        _raw_gmail("g002_huge_64kb", "gt2", "Mega <deals@mega.example.com>", "年度限時折扣 50% off", ["INBOX", "CATEGORY_PROMOTIONS"], {"mimeType": "text/plain", "body": {"data": _b64(huge_text)}}),
        _raw_gmail("g003_replied", "gt_replied", "Vendor <campaign@vendor.example.com>", "會員限時優惠專案", ["INBOX", "CATEGORY_PROMOTIONS"], {"mimeType": "text/plain", "body": {"data": _b64("限時優惠折價活動。")}}),
        _raw_gmail("g004_pure_promo", "gt4", "Pure <deals@purepromo.example.com>", "週末限定優惠 30% off", ["INBOX", "CATEGORY_PROMOTIONS", "User/Promo"], {"mimeType": "text/plain", "body": {"data": _b64("全館免運折扣中。")}}),
        _raw_gmail("g005_spam", "gt5", "Spam <x@spam.example.net>", "Win a free prize now", ["SPAM"], {"mimeType": "text/plain", "body": {"data": _b64("Click here to claim prize.")}}, unsub=""),
    ]
    seam_core_emails = [gs.normalize_gmail_message(m, "2026-12-13T00:00:00Z", ["gt_replied"]) for m in seam_raw_msgs]
    res_seam = ms.invoke_rust_core(CORE_BIN, ms.build_core_payload([seam_core_emails], [], True, 30))
    seam_by_id = {r["message_id"]: r for r in res_seam["records"]}

    extra_pass = dict(seam_by_id["g004_pure_promo"], message_id="g006_pure_promo_2")
    plan_seam = hr.build_cleanup_plan(res_seam["stage"], res_seam["scan_complete"], res_seam["records"] + [extra_pass], [])
    custom_labels = gs.collect_custom_label_names(plan_seam["operations"])
    label_map = {name: f"Label_{i}_{name}" for i, name in enumerate(custom_labels, 1)}
    sim_box = {"g004_pure_promo": {"INBOX", "CATEGORY_PROMOTIONS", "User/Promo"}, "g005_spam": {"SPAM"}, "g006_pure_promo_2": {"INBOX", "User/KeepTag"}}
    sim_box_orig = {k: set(v) for k, v in sim_box.items()}
    wal_lines: list[str] = []
    for idx, op in enumerate(plan_seam["operations"], 1):
        add_ids = [label_map.get(lb, lb) for lb in op["add_labels"]]
        rem_ids = [label_map.get(lb, lb) for lb in op["remove_labels"]]
        wal_lines.append(json.dumps(gs.make_wal_record(plan_seam["plan_hash"], op["message_id"], add_ids, rem_ids, "PENDING", "")))
        if idx == 3:
            wal_lines.append(json.dumps(gs.make_wal_record(plan_seam["plan_hash"], op["message_id"], add_ids, rem_ids, "FAILED", "HttpError 429")))
            break
        sim_box[op["message_id"]] = (sim_box[op["message_id"]] - set(rem_ids)) | set(add_ids)
        wal_lines.append(json.dumps(gs.make_wal_record(plan_seam["plan_hash"], op["message_id"], add_ids, rem_ids, "APPLIED", "")))
    rb_actions = gs.compute_rollback_actions(wal_lines)
    for act in rb_actions:
        sim_box[act["message_id"]] = (sim_box[act["message_id"]] - set(act["remove_labels"])) | set(act["add_labels"])

    checks = {
        "v12_html_only_invoice_block": seam_by_id["g001_html_invoice"]["kind"] == "Block" and seam_by_id["g001_html_invoice"]["rule_id"] == "hard.finance",
        "v12_over_64kb_honest_truncated_undecided": seam_by_id["g002_huge_64kb"]["kind"] == "Undecided" and seam_by_id["g002_huge_64kb"]["rule_id"] == "integrity.body_truncated",
        "v12_inbox_replied_thread_block": seam_by_id["g003_replied"]["kind"] == "Block" and seam_by_id["g003_replied"]["rule_id"] == "hard.user_replied",
        "v12_true_wal_429_rollback_with_spam_label": custom_labels == ["Zhiyi-SpamTrash", "Zhiyi-ToDelete"] and len(rb_actions) == 2 and sim_box == sim_box_orig,
    }
    return checks, seam_core_emails, res_seam


def _run_v13_big_map_checks(seam_core_emails: list[dict], res_seam: dict) -> tuple[dict[str, bool], int]:
    pending = bm.compute_pending_ids(["m1", "m2", "m1", "m3", "m4"], ["m2"])
    meta_rows = [bm.classify_metadata_row(e, 2026) for e in seam_core_emails]
    meta_rows.append(bm.classify_metadata_row({
        "message_id": "ruten_1", "thread_id": "tr1", "from_raw": "Ruten <notice@rutenmail.com.tw>",
        "subject": "限時免運優惠", "labels": ["INBOX", "CATEGORY_PROMOTIONS"], "year": 2023,
        "has_list_unsubscribe": True, "unsubscribe_url": "https://rutenmail.com.tw/unsub",
    }, 2026))
    bmap = bm.build_big_map_summary(meta_rows, len(meta_rows), 10)
    bmap_md = bm.render_big_map_markdown(bmap)
    subs_list = bm.build_subscriptions_summary(meta_rows)
    subs_md = bm.render_subscriptions_markdown(subs_list)

    rescue_raw = [
        _raw_gmail("res_bank", "trb", "Cathay <eservice@cathaybk.com.tw>", "信用卡電子對帳單", ["SPAM"], {"mimeType": "text/plain", "body": {"data": _b64("本期對帳單金額 NT$ 12,000。")}}, unsub=""),
        _raw_gmail("res_gov_trash", "trg", "財政部 <noreply@einvoice.nat.gov.tw>", "電子發票中獎通知", ["TRASH"], {"mimeType": "text/plain", "body": {"data": _b64("您有一張電子發票中獎。")}}, unsub=""),
    ]
    phish_raw = _raw_gmail("res_phish", "trp", "Fake <alert@evil.example>", "對帳單異常通知", ["SPAM"], {"mimeType": "text/plain", "body": {"data": _b64("請點連結驗證帳單。")}}, unsub="")
    phish_raw["payload"]["headers"][2]["value"] = "mx.google.com; spf=fail; dkim=fail"
    rescue_raw.append(phish_raw)
    rescue_origins = {"res_bank": "SPAM", "res_gov_trash": "TRASH", "res_phish": "SPAM"}
    rescue_norm = []
    for raw_item in rescue_raw:
        n = gs.normalize_gmail_message(raw_item, "2026-12-13T00:00:00Z", [])
        if rescue_origins[n["message_id"]] == "TRASH":
            n["in_spam"] = True
        rescue_norm.append(n)
    res_rescue = ms.invoke_rust_core(CORE_BIN, ms.build_core_payload([rescue_norm], [], True, 30))
    rescue_md = bm.render_rescue_markdown(res_rescue["records"], rescue_origins)

    dom_scope_ok = bm.is_domain_scope_complete("from:mall.example.com older_than:2y", True)
    rec_drill = hr.build_hygiene_recommendations(res_seam["stage"], dom_scope_ok, res_seam["records"], res_seam["domain_stats"])
    plan_drill = hr.build_cleanup_plan(res_seam["stage"], True, res_seam["records"], [])

    checks = {
        "v13_big_map_resumable_map_only": pending == ["m1", "m3", "m4"] and bmap["mode"] == "MAP_ONLY" and bmap["can_generate_cleanup_plan"] is False and bmap["complete"] is True and "MAP_ONLY" in bmap_md,
        "v13_subs_summary_with_dual_purpose_guard": any(s["from_addr"] == "notice@rutenmail.com.tw" and s["dual_purpose_warning"] is True and s["requires_check_before_auto_archive"] is True for s in subs_list) and "zhiyimail check" in subs_md,
        "v13_rescue_spam_and_trash_separates_phishing": "[SPAM]" in rescue_md and "[TRASH]" in rescue_md and "auth=fail" in rescue_md and "res_bank" in {r["message_id"] for r in res_rescue["records"] if r["spam_rescue_review"]} and "res_gov_trash" in {r["message_id"] for r in res_rescue["records"] if r["spam_rescue_review"]} and "res_phish" in {r["message_id"] for r in res_rescue["records"] if r["phishing_suspect"]},
        "v13_drilldown_check_finalizes_plan_with_domain_filter_guard": dom_scope_ok is False and rec_drill["auto_archive_domain_filters"] == [] and plan_drill["status"] == "READY" and plan_drill["operation_count"] >= 1,
    }
    return checks, len(rescue_norm)


def _run_v010_imap_checks() -> dict[str, bool]:
    imap_list_lines = [
        '(\\HasNoChildren) "/" "INBOX"',
        '(\\HasNoChildren \\Junk) "/" "[Gmail]/&V4NXPpD1TvY-"',
        '(\\HasNoChildren \\Trash) "/" "[Gmail]/&V4NXPnCuTvY-"',
    ]
    found_junk = is_.find_special_use_folder(imap_list_lines, "\\Junk", ["[Gmail]/Spam", "Spam"])
    imap_meta = is_.parse_imap_meta_line('1 (UID 777 X-GM-THRID 888 FLAGS (\\Seen \\Flagged) X-GM-LABELS ("\\Inbox"))')
    raw_rfc822_invoice = (
        "From: Billing <billing@example.com>\r\n"
        "Subject: =?utf-8?B?6Zu75a2Q55m856Wo?=\r\n"
        "Date: Mon, 01 Jan 2024 00:00:00 +0000\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        "\r\n"
        "<html><body><p>Invoice #9910 total amount due USD 120.00</p></body></html>"
    )
    imap_core_email = is_.parse_rfc822_text_to_core(imap_meta["uid"], imap_meta["thread_id"], ["INBOX"], False, raw_rfc822_invoice, "2026-12-13T00:00:00Z", [], False)
    imap_core_email["parse_error"] = bool(imap_core_email.get("parse_error"))
    res_imap = ms.invoke_rust_core(CORE_BIN, ms.build_core_payload([[imap_core_email]], [], True, 30))
    rec_imap = res_imap["records"][0]
    return {
        "v010_imap_rfc6154_localized_folder_discovery": found_junk == '"[Gmail]/&V4NXPpD1TvY-"' and imap_meta["uid"] == "777" and imap_meta["is_starred"] is True and "STARRED" in imap_meta["labels"],
        "v010_imap_rfc822_mime_and_html_to_core": imap_core_email["subject"] == "電子發票" and "Invoice #9910" in imap_core_email["body_raw"] and rec_imap["kind"] == "Block" and rec_imap["rule_id"] == "hard.finance",
    }



def _run_v011_checks() -> dict[str, bool]:
    from zhiyimail.units import imap_protocol as ip
    from zhiyimail.adapters import imap_local_adapter as ila
    import subprocess, tempfile, zipfile

    # 1) imap_protocol capability / search / apply guard / WAL ref roundtrip
    c_gm = ip.detect_imap_capabilities("* CAPABILITY IMAP4rev1 UIDPLUS X-GM-EXT-1")
    c_up = ip.detect_imap_capabilities("* CAPABILITY IMAP4rev1 UIDPLUS")
    c_ba = ip.detect_imap_capabilities("* CAPABILITY IMAP4rev1")
    s_gm = ip.translate_imap_search("from:a@b.com", "gmail_ext", "2026-12-14")
    s_std = ip.translate_imap_search("from:news@a.com older_than:30d", "standard_uidplus", "2026-12-14")
    s_bad = ip.translate_imap_search("has:attachment", "standard_uidplus", "2026-12-14")
    g_gm = ip.plan_imap_apply_guard("gmail_ext")
    g_up = ip.plan_imap_apply_guard("standard_uidplus")
    g_ba = ip.plan_imap_apply_guard("standard_basic")
    w_gm = ip.build_imap_wal_ref("gmail_ext", "101", "1278455344230334865", None)
    p_gm = ip.parse_imap_wal_ref(w_gm)
    cu = ip.parse_copyuid_response(["[COPYUID 99 101 505] COPY completed"])
    w_up = ip.build_imap_wal_ref("standard_uidplus", "101", "", cu)
    p_up = ip.parse_imap_wal_ref(w_up)
    w_bad_src = ip.build_imap_wal_ref("standard_uidplus", "999", "", cu)
    ok_proto = (
        c_gm["provider_mode"] == "gmail_ext"
        and c_up["provider_mode"] == "standard_uidplus"
        and c_ba["provider_mode"] == "standard_basic"
        and s_gm == {"ok": True, "mode": "gm_raw", "tokens": ["X-GM-RAW", '"from:a@b.com"'], "error": ""}
        and s_std == {"ok": True, "mode": "standard", "tokens": ["FROM", '"news@a.com"', "BEFORE", "14-Nov-2026"], "error": ""}
        and s_bad["ok"] is False and s_bad["tokens"] == []
        and g_gm["allowed"] is True and g_up["allowed"] is True and g_ba["allowed"] is False
        and w_gm == "gm:1278455344230334865" and p_gm["kind"] == "gmail_msgid" and p_gm["gm_msgid"] == "1278455344230334865"
        and w_up == "uidplus:99:505" and p_up["kind"] == "uidplus" and p_up["uidvalidity"] == "99" and p_up["dst_uid"] == "505"
        and w_bad_src == ""
    )

    # 2) SSOT sync check: zhiyimail/units/*.py == py工作/<unit>/<unit>.py
    units = ["big_map", "gmail_seam", "hygiene_rules", "imap_seam", "imap_protocol", "mail_shell"]
    ok_ssot = all(
        (ROOT / "zhiyimail" / "units" / f"{u}.py").read_bytes() == (ROOT / "py工作" / u / f"{u}.py").read_bytes()
        for u in units
    )

    # 3) Clean-env outside-repo wheel smoke test (uses built dist/zhiyimail-*.whl if present)
    wheels = sorted((ROOT / "dist").glob("zhiyimail-*.whl"))
    ok_wheel = False
    if wheels:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            site_dir = td_path / "site"
            work_dir = td_path / "workdir"
            site_dir.mkdir()
            work_dir.mkdir()
            with zipfile.ZipFile(wheels[-1]) as zf:
                zf.extractall(site_dir)
            env = {**os.environ, "PYTHONPATH": str(site_dir)}
            probe = (
                "from pathlib import Path; "
                "from zhiyimail.units import big_map, gmail_seam, hygiene_rules, imap_seam, imap_protocol, mail_shell; "
                "from zhiyimail.adapters import core_locator, imap_io, imap_local_adapter, gmail_local_adapter; "
                "out = Path(imap_local_adapter.default_out_dir()).resolve(); "
                "assert out == (Path.cwd().resolve() / 'out'), out; "
                "import sys; sys.argv=['zhiyimail', '--help']; imap_local_adapter.main()"
            )
            r = subprocess.run([sys.executable, "-c", probe], cwd=work_dir, env=env, capture_output=True, text=True)
            ok_wheel = (r.returncode == 0 and "usage" in r.stdout.lower())

    return {
        "v011_imap_protocol_capability_search_and_wal_refs": ok_proto,
        "v011_package_units_ssot_sync": ok_ssot,
        "v011_wheel_clean_env_outside_repo_smoke": ok_wheel,
    }


def main() -> int:
    checks, info = _run_core_fixture_checks()
    v12_checks, seam_core_emails, res_seam = _run_v12_seam_checks()
    v13_checks, rescue_count = _run_v13_big_map_checks(seam_core_emails, res_seam)
    v010_checks = _run_v010_imap_checks()
    v011_checks = _run_v011_checks()
    checks.update(v12_checks)
    checks.update(v13_checks)
    checks.update(v010_checks)
    checks.update(v011_checks)

    print(f"zhiyimail v0.1.1 E2E acceptance ({info['core_count']} + {len(seam_core_emails)} seam + {rescue_count} rescue + 1 imap emails) completed in {info['elapsed_ms']:.1f} ms")
    for k, v in checks.items():
        print(f"  [{'PASS' if v else 'FAIL'}] {k}")
    rec_full, plan_full = info["rec_full"], info["plan_full"]
    print(f"Decision cards: {len(info['cards'])} | Unsubscribe targets: {len(rec_full['unsubscribe_targets'])} | Domain filters: {info['auto_domains']} | Spam rescues: {[c['message_id'] for c in rec_full['spam_rescue_candidates']]}")
    print(f"Plan ops: {plan_full['operation_count']} | Plan hash: {plan_full['plan_hash'][:16]}...")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
