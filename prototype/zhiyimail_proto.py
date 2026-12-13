#!/usr/bin/env python3
"""zhiyimail v0.4 Prototype — Final clean-boundary verification before Zhiyi structure_map.md."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# Small, high-SNR hard-protection keywords (no multi-language bloat; unknown important mail falls safely to UNDECIDED)
PROTECT_KEYWORDS = {
    "finance": ["發票", "收據", "對帳單", "帳單", "報稅", "所得稅", "保單", "invoice", "receipt", "billing", "statement", "tax"],
    "legal": ["合約", "契約", "訴訟", "律師", "contract", "agreement"],
    "security_perm": ["恢復碼", "備用碼", "密碼已變更", "異地登入", "recovery code", "backup code", "password changed"],
}

EPHEMERAL_OTP_KEYWORDS = ["驗證碼", "動態密碼", "verification code", "one-time code", "otp", "passcode"]

# Principle 1: Positive promo content signals ONLY (NEVER include unsubscribe / 取消訂閱 / 退訂!)
PROMO_CONTENT_SIGNALS = [
    "優惠", "折扣", "折起", "免運", "搶購", "促銷", "廣告", "電子報", "特價",
    "promo", "discount", "sale", "newsletter", "coupon", "deal",
]
DISCOUNT_RE = re.compile(r"(?:\d{1,2}(?:\.\d)?\s*折|\d{1,2}%\s*off)", re.IGNORECASE)

CURRENCY_RE = re.compile(r"(?:(?:NT\$|US\$|USD|TWD|EUR|\$|£|¥)\s?\d[\d,]*(?:\.\d{1,2})?|\d[\d,]*\s*元)", re.IGNORECASE)
CHARGE_VERB_RE = re.compile(r"(?:charged|paid|billed|renewed|debited|payment\s+received|扣款|刷卡消費|刷卡成功|付款成功|入帳|匯款)", re.IGNORECASE)

# Principle 2: Strip structural boilerplate footer (disclaimers & unsubscribe footers) before content scanning
DISCLAIMER_RE = re.compile(
    r"(?:免責聲明|機密聲明|Confidentiality\s+Notice|DISCLAIMER\s*:|This\s+email\s+and\s+any\s+attachments\s+are\s+confidential).*",
    re.IGNORECASE | re.DOTALL,
)

SYSTEM_TOOL_SENDERS = ("notifications@github.com", "noreply@gitlab.com", "notifications@bitbucket.org")
DOC_ATTACHMENT_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".7z", ".rar", ".csv", ".ics", ".pem", ".key"}
SENTENCE_SPLIT = re.compile(r"(?<=[。！？.!?\n])\s*")


def strip_disclaimer(body: str) -> tuple[str, bool]:
    cleaned, count = DISCLAIMER_RE.subn("", body)
    return cleaned.strip(), count > 0


def extract_content_zones(body: str, n: int = 2) -> tuple[str, str, bool]:
    cleaned, stripped = strip_disclaimer(body)
    sents = [s.strip() for s in SENTENCE_SPLIT.split(cleaned) if s.strip()]
    if not sents:
        return "", "", stripped
    head = " ".join(sents[:n])
    tail = " ".join(sents[-n:]) if len(sents) > n else head
    return head[:300], tail[:300], stripped


def sender_domain(from_addr: str) -> str:
    if "@" in from_addr:
        return from_addr.split("@", 1)[1].strip().lower().rstrip(">")
    return "unknown"


def find_keyword(fields: dict[str, str], keyword_map: dict[str, list[str]]) -> tuple[str, str, str] | None:
    for fname, text in fields.items():
        low = text.lower()
        for cat, words in keyword_map.items():
            for w in words:
                if w.lower() in low:
                    return cat, fname, w
    return None


def find_promo_content(fields: dict[str, str]) -> tuple[str, str] | None:
    for fname, text in fields.items():
        low = text.lower()
        for w in PROMO_CONTENT_SIGNALS:
            if w.lower() in low:
                return fname, w
        m = DISCOUNT_RE.search(text)
        if m:
            return fname, m.group(0)
    return None


def find_charge_signal(fields: dict[str, str]) -> tuple[str, str] | None:
    for fname, text in fields.items():
        cm = CURRENCY_RE.search(text)
        vm = CHARGE_VERB_RE.search(text)
        if cm and vm:
            return fname, f"{vm.group(0)} + {cm.group(0)}"
    return None


def is_system_tool_notice(mail: dict[str, Any]) -> bool:
    from_low = mail.get("from", "").lower()
    return any(s in from_low for s in SYSTEM_TOOL_SENDERS)


def core_verdict_all(emails: list[dict[str, Any]], min_age_days: int = 30) -> list[dict[str, Any]]:
    # Pre-gate: duplicate message_id check
    ids = [e.get("message_id", "") for e in emails]
    assert len(ids) == len(set(ids)), "Duplicate message_id!"

    # Pre-pass: Thread-level protection propagation
    protected_threads: dict[str, str] = {}
    for e in emails:
        tid = e.get("thread_id", "")
        if not tid:
            continue
        if e.get("is_starred"):
            protected_threads[tid] = "starred"
        elif e.get("user_replied") and tid not in protected_threads:
            protected_threads[tid] = "replied"

    return [core_verdict_one(mail, protected_threads, min_age_days) for mail in emails]


def core_verdict_one(mail: dict[str, Any], protected_threads: dict[str, str], min_age_days: int = 30) -> dict[str, Any]:
    mid = mail.get("message_id", "")
    tid = mail.get("thread_id", "")
    gates_passed: list[str] = []
    head, tail, disc_stripped = extract_content_zones(mail.get("body", ""))
    # Content fields (subject + head + cleaned tail)
    fields = {"subject": mail.get("subject", ""), "head": head, "tail": tail}
    age_days = int(mail.get("age_days", 0))
    in_spam = bool(mail.get("in_spam"))
    auth_status = mail.get("auth_status", "unknown")

    # Gate 1: Integrity
    if mail.get("parse_error") or not mid or not mail.get("from") or not mail.get("subject"):
        return {
            "message_id": mid, "kind": "UNDECIDED", "pass_channel": None, "spam_rescue": False, "phishing_suspect": False,
            "gate_id": "gate.v1.integrity", "rule_id": "integrity.missing_or_corrupt",
            "matched_field": "record", "matched_excerpt": "parse_error or empty subject/from",
            "gates_passed": gates_passed,
        }
    gates_passed.append("gate.v1.integrity")

    # Gate 2: Hard Protect
    if mail.get("is_starred"):
        return {
            "message_id": mid, "kind": "BLOCK", "pass_channel": None, "spam_rescue": in_spam and auth_status == "pass", "phishing_suspect": False,
            "gate_id": "gate.v1.hard_protect", "rule_id": "protect.flag.starred",
            "matched_field": "is_starred", "matched_excerpt": "true", "gates_passed": gates_passed,
        }
    if mail.get("user_replied"):
        return {
            "message_id": mid, "kind": "BLOCK", "pass_channel": None, "spam_rescue": in_spam and auth_status == "pass", "phishing_suspect": False,
            "gate_id": "gate.v1.hard_protect", "rule_id": "protect.flag.replied",
            "matched_field": "user_replied", "matched_excerpt": "true", "gates_passed": gates_passed,
        }
    if tid and tid in protected_threads:
        return {
            "message_id": mid, "kind": "BLOCK", "pass_channel": None, "spam_rescue": in_spam and auth_status == "pass", "phishing_suspect": False,
            "gate_id": "gate.v1.hard_protect", "rule_id": f"protect.thread.{protected_threads[tid]}",
            "matched_field": "thread_id", "matched_excerpt": tid, "gates_passed": gates_passed,
        }
    otp_hit = None
    for fname, text in fields.items():
        for w in EPHEMERAL_OTP_KEYWORDS:
            if w.lower() in text.lower():
                otp_hit = (fname, w)
                break
        if otp_hit:
            break
    if otp_hit and age_days <= min_age_days:
        return {
            "message_id": mid, "kind": "BLOCK", "pass_channel": None, "spam_rescue": in_spam and auth_status == "pass", "phishing_suspect": False,
            "gate_id": "gate.v1.hard_protect", "rule_id": "protect.security.recent_otp",
            "matched_field": otp_hit[0], "matched_excerpt": otp_hit[1], "gates_passed": gates_passed,
        }
    kw = find_keyword(fields, PROTECT_KEYWORDS)
    if kw:
        cat, fname, word = kw
        if in_spam and auth_status == "fail":
            return {
                "message_id": mid, "kind": "UNDECIDED", "pass_channel": None, "spam_rescue": False, "phishing_suspect": True,
                "gate_id": "gate.v1.hard_protect", "rule_id": f"phishing.spoofed_{cat}",
                "matched_field": fname, "matched_excerpt": f"{word} (auth=fail)", "gates_passed": gates_passed,
            }
        return {
            "message_id": mid, "kind": "BLOCK", "pass_channel": None, "spam_rescue": in_spam and auth_status == "pass", "phishing_suspect": False,
            "gate_id": "gate.v1.hard_protect", "rule_id": f"protect.keyword.{cat}",
            "matched_field": fname, "matched_excerpt": word, "gates_passed": gates_passed,
        }
    charge = find_charge_signal(fields)
    if charge:
        fname, excerpt = charge
        return {
            "message_id": mid, "kind": "BLOCK", "pass_channel": None, "spam_rescue": in_spam and auth_status == "pass", "phishing_suspect": False,
            "gate_id": "gate.v1.hard_protect", "rule_id": "protect.keyword.finance_charge",
            "matched_field": fname, "matched_excerpt": excerpt, "gates_passed": gates_passed,
        }
    gates_passed.append("gate.v1.hard_protect")

    # Gate 3: Conflict
    doc_exts = sorted({e.lower() for e in mail.get("attachment_exts", []) if e.lower() in DOC_ATTACHMENT_EXTS})
    if doc_exts:
        return {
            "message_id": mid, "kind": "UNDECIDED", "pass_channel": None, "spam_rescue": False, "phishing_suspect": False,
            "gate_id": "gate.v1.conflict", "rule_id": "conflict.doc_attachment",
            "matched_field": "attachment_exts", "matched_excerpt": ",".join(doc_exts), "gates_passed": gates_passed,
        }
    if age_days < min_age_days:
        return {
            "message_id": mid, "kind": "UNDECIDED", "pass_channel": None, "spam_rescue": False, "phishing_suspect": False,
            "gate_id": "gate.v1.conflict", "rule_id": "conflict.too_recent",
            "matched_field": "age_days", "matched_excerpt": str(age_days), "gates_passed": gates_passed,
        }
    gates_passed.append("gate.v1.conflict")

    # Gate 4: Clear Pass (strict positive content evidence; NEVER pass on bare 'unsubscribe')
    if otp_hit and age_days > min_age_days and mail.get("is_bulk_auto"):
        gates_passed.append("gate.v1.clear_pass")
        return {
            "message_id": mid, "kind": "PASS", "pass_channel": "system_notice", "spam_rescue": False, "phishing_suspect": False,
            "gate_id": "gate.v1.clear_pass", "rule_id": "pass.expired_otp",
            "matched_field": otp_hit[0], "matched_excerpt": f"{otp_hit[1]} ({age_days}d)", "gates_passed": gates_passed,
        }
    if is_system_tool_notice(mail) and mail.get("is_bulk_auto"):
        gates_passed.append("gate.v1.clear_pass")
        return {
            "message_id": mid, "kind": "PASS", "pass_channel": "system_notice", "spam_rescue": False, "phishing_suspect": False,
            "gate_id": "gate.v1.clear_pass", "rule_id": "pass.old_system_notice",
            "matched_field": "from", "matched_excerpt": sender_domain(mail.get("from", "")), "gates_passed": gates_passed,
        }
    promo = find_promo_content(fields)
    if (mail.get("has_list_unsubscribe") or mail.get("is_bulk_auto")) and promo:
        fname, word = promo
        gates_passed.append("gate.v1.clear_pass")
        return {
            "message_id": mid, "kind": "PASS", "pass_channel": "promo_marketing", "spam_rescue": False, "phishing_suspect": False,
            "gate_id": "gate.v1.clear_pass", "rule_id": "pass.bulk_promo_signal",
            "matched_field": fname, "matched_excerpt": word + (" [disclaimer_stripped]" if disc_stripped else ""), "gates_passed": gates_passed,
        }

    return {
        "message_id": mid, "kind": "UNDECIDED", "pass_channel": None, "spam_rescue": False, "phishing_suspect": False,
        "gate_id": "gate.v1.default_undecided", "rule_id": "undecided.no_clear_pass_signal",
        "matched_field": "subject", "matched_excerpt": mail.get("subject", "")[:40],
        "gates_passed": gates_passed,
    }


def run_demo(snapshot_path: Path, out_dir: Path) -> None:
    emails = [json.loads(line) for line in snapshot_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    verdicts = core_verdict_all(emails)
    assert len(verdicts) == len(emails), "Closed coverage mismatch!"
    by_id = {e["message_id"]: e for e in emails}
    counts = Counter(v["kind"] for v in verdicts)
    print(f"=== v0.4 原型最終驗證 ({len(verdicts)}/{len(emails)} 封閉覆蓋) ===")
    print(f"PASS={counts['PASS']}  BLOCK={counts['BLOCK']}  UNDECIDED={counts['UNDECIDED']}\n")
    for v in verdicts:
        tag = "[SPAM_RESCUE]" if v["spam_rescue"] else ("[PHISHING!]" if v["phishing_suspect"] else "")
        ch = f"({v['pass_channel']})" if v["pass_channel"] else ""
        print(f"  {v['message_id']:<5} -> {v['kind']:<9} {ch:<17} {tag:<13} | {v['rule_id']:<30} | {v['matched_field']}: {v['matched_excerpt']}")

    # Principle 3: Domain-level hygiene invariant — NEVER suggest blocking/unsubscribing any domain with >=1 BLOCK email!
    blocked_domains = {sender_domain(by_id[v["message_id"]]["from"]) for v in verdicts if v["kind"] == "BLOCK"}
    promo_pass = [v["message_id"] for v in verdicts if v["kind"] == "PASS" and v["pass_channel"] == "promo_marketing"]
    unsub = sorted({
        (sender_domain(by_id[m]["from"]), by_id[m]["list_unsubscribe"])
        for m in promo_pass
        if by_id[m].get("list_unsubscribe")
        and not by_id[m].get("in_spam")
        and by_id[m].get("auth_status") == "pass"
        and sender_domain(by_id[m]["from"]) not in blocked_domains
    })

    # Verify reversible apply + rollback (including archived m026 with no INBOX label!)
    mailbox = {e["message_id"]: list(e["labels"]) for e in emails}
    rb = []
    for v in verdicts:
        if v["kind"] == "PASS":
            mid = v["message_id"]
            old_lb = list(mailbox[mid])
            mailbox[mid] = [lb for lb in old_lb if lb != "INBOX"] + ["Zhiyi-ToDelete"]
            rb.append({"message_id": mid, "old_labels": old_lb, "new_labels": mailbox[mid]})
    for entry in rb:
        mailbox[entry["message_id"]] = entry["old_labels"]
    restored_ok = all(mailbox[e["message_id"]] == e["labels"] for e in emails)

    print("\n=== 收信規則與可逆回寫檢查 ===")
    print("  安全退訂／自動歸檔網域 (0 BLOCK + 純促銷 + auth=pass):", [d for d, _ in unsub])
    print("  SPAM 救回候選 (須人類核對網域)                      :", [v["message_id"] for v in verdicts if v["spam_rescue"]])
    print("  疑似釣魚攔截 (不救回、不退訂)                       :", [v["message_id"] for v in verdicts if v["phishing_suspect"]])
    print(f"  可逆回寫與一鍵還原一致性 (含已封存 m026)            : {restored_ok} ({len(rb)} 筆)")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--snapshot", default="zhiyimail/prototype/sample_inbox.jsonl")
    p.add_argument("--out", default="zhiyimail/prototype/out")
    args = p.parse_args()
    run_demo(Path(args.snapshot), Path(args.out))
