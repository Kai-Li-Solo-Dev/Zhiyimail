#!/usr/bin/env python3
"""End-to-end prototype of the Core x AI x Human collaboration loop on 43 real Gmail samples.
Demonstrates:
  1. Tightened v1.1 Fail-Closed Core (.gov absolute block; no blind CATEGORY_PROMOTIONS auto-pass)
  2. Structured UNDECIDED Decision Cards (bucket x sender_address)
  3. AI Assist Layer (priority tiers, semantic sub-split, dual-purpose sender warning)
  4. Human Batch Decision -> SHA-256 signed delta cleanup plan (--dry-run verified)
"""

import hashlib
import json
import re
from collections import defaultdict, Counter
from pathlib import Path

# Reuse real 43-email corpus & regexes from v1.1 prototype
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import zhiyimail_v1_1_proto as base

GENERIC_NOTICE_LOCALPARTS = {"notice", "no-reply", "noreply", "service", "eservice", "info", "support", "automail"}

def evaluate_tight_core(email: dict) -> dict:
    """Tightened v1.1 core:
    - .gov / .gov.tw is ALWAYS hard-blocked (zero exceptions).
    - Gate 4 promo pass requires an explicit promo signal in Subject (never blindly trusting CATEGORY_PROMOTIONS).
    """
    addr, domain = base.extract_addr(email["from_raw"])
    subj = email.get("subject", "")
    body = email.get("body_raw", "")
    full = f"{subj}\n{body}"
    labels = set(email.get("labels", []))
    age = email.get("age_days", 400)
    atts = {a.lower().lstrip(".") for a in email.get("attachments", [])}

    # Gate 2: Hard Protect
    if email.get("is_starred") or email.get("user_replied") or "SENT" in labels or "DRAFT" in labels:
        return {"kind": "Block", "rule": "hard.permanent_anchor", "addr": addr, "domain": domain}
    if base.is_gov_domain(domain):
        return {"kind": "Block", "rule": "hard.gov_domain", "addr": addr, "domain": domain}
    if hit := base.match_any(base.HARD_FINANCE_PATTERNS, full):
        return {"kind": "Block", "rule": f"hard.finance:{hit}", "addr": addr, "domain": domain}
    if hit := base.match_any(base.HARD_LEGAL_PATTERNS, full):
        return {"kind": "Block", "rule": f"hard.legal:{hit}", "addr": addr, "domain": domain}
    if hit := base.match_any(base.HARD_SECURITY_PATTERNS, full):
        return {"kind": "Block", "rule": f"hard.security:{hit}", "addr": addr, "domain": domain}
    if base.match_any(base.OTP_PATTERNS, full) and age <= 30:
        return {"kind": "Block", "rule": "hard.recent_otp", "addr": addr, "domain": domain}

    # Gate 3: Conflict
    if atts & base.DOC_ATTACH_EXTS:
        return {"kind": "Undecided", "rule": "conflict.doc_attachment", "addr": addr, "domain": domain}
    if age <= 30:
        return {"kind": "Undecided", "rule": "conflict.too_recent", "addr": addr, "domain": domain}
    if email.get("auth_status") != "pass":
        return {"kind": "Undecided", "rule": "conflict.auth_fail", "addr": addr, "domain": domain}

    # Gate 4: Clear Pass (Strict P1 — explicit subject promo signal required)
    if base.match_any(base.OTP_PATTERNS, full) and age > 30:
        return {"kind": "Pass", "rule": "pass.expired_otp", "addr": addr, "domain": domain}
    if (email.get("has_list_unsubscribe") or email.get("is_bulk_auto")) and base.match_any(base.PROMO_SUBJECT_PATTERNS, subj):
        if any(k in domain for k in ("bank", "cathaysec", "cathaybk", "bok.com.tw")):
            return {"kind": "Undecided", "rule": "conflict.finance_domain_promo", "addr": addr, "domain": domain}
        return {"kind": "Pass", "rule": "pass.bulk_promo_subject", "addr": addr, "domain": domain}

    return {"kind": "Undecided", "rule": "default.undecided", "addr": addr, "domain": domain}

def is_dual_purpose_risk(addr: str, domain_verdicts: Counter) -> bool:
    local = addr.split("@", 1)[0]
    if domain_verdicts["Block"] > 0:
        return True
    return local in GENERIC_NOTICE_LOCALPARTS

def build_decision_cards(evaluated: list[tuple[dict, dict, str]]) -> list[dict]:
    domain_counts = defaultdict(Counter)
    for _, v, _ in evaluated:
        domain_counts[v["domain"]][v["kind"]] += 1

    grouped = defaultdict(list)
    for e, v, b in evaluated:
        if v["kind"] == "Undecided":
            grouped[(b, v["addr"])].append((e, v))

    cards = []
    for idx, ((bucket, addr), items) in enumerate(sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0])), 1):
        domain = items[0][1]["domain"]
        years = sorted({e["year"] for e, _ in items})
        has_doc = any(set(a.lower() for a in e.get("attachments", [])) & base.DOC_ATTACH_EXTS for e, _ in items)
        cards.append({
            "card_id": f"CARD-{idx:02d}",
            "bucket": bucket,
            "sender": addr,
            "domain": domain,
            "count": len(items),
            "year_span": f"{years[0]}" if len(years) == 1 else f"{years[0]}-{years[-1]}",
            "has_doc_attachment": has_doc,
            "dual_purpose_warning": is_dual_purpose_risk(addr, domain_counts[domain]),
            "message_ids": [e["id"] for e, _ in items],
            "sample_subjects": [e["subject"][:52] for e, _ in items[:2]],
            "items_ref": items,
        })
    return cards

def ai_assist_annotate(cards: list[dict]) -> list[dict]:
    """Simulated AI Assist Layer: reads ONLY structured Decision Cards (never raw 184k inbox).
    Assigns review tiers, semantic sub-splits, and hygiene warnings.
    """
    annotated = []
    for c in cards:
        b = c["bucket"]
        notes = []
        sub_split = None

        if b in ("social_digest", "hr_matching_digest"):
            tier = "TIER_1_BATCH_ARCHIVE"
            ai_rec = "ARCHIVE_ALL"
            notes.append("純動態／自動配對摘要、0 回覆、0 文件附件，適合整批移出收件匣")
        elif b == "content_newsletter":
            tier = "TIER_1_BATCH_ARCHIVE"
            ai_rec = "ASK_PREFERENCE"
            notes.append("主觀閱讀型電子報／品牌內容（非折扣促銷），依個人閱讀習慣整批留或清")
        elif b == "hr_applicant_reply":
            tier = "TIER_2_SEMANTIC_SPLIT"
            ai_rec = "SPLIT_BY_STATUS"
            # AI reads only head_snippet to split declined vs active/foreign-language replies
            declined = [e["id"] for e, _ in c["items_ref"] if "婉拒" in e["subject"]]
            active = [e["id"] for e, _ in c["items_ref"] if "婉拒" not in e["subject"]]
            sub_split = {"declined_or_closed": declined, "active_or_multilingual": active}
            notes.append(f"偵測到多輪／跨語言求職回覆：可先清婉拒({len(declined)})，保留進行中／外語對話({len(active)})")
        elif b in ("social_dm", "finance_related_notice"):
            tier = "TIER_2_SEMANTIC_SPLIT"
            ai_rec = "KEEP_UNLESS_CONFIRMED"
            notes.append("含私訊通知或金融網域行銷，建議人工確認後再動")
        else:  # booking_order, system_dev_notice, human_or_other
            tier = "TIER_3_KEEP_OR_INSPECT"
            ai_rec = "KEEP"
            if c["has_doc_attachment"]:
                notes.append("含文件附件（PDF 等），AI 可按需開啟單封摘要，預設保留")
            else:
                notes.append("訂票／帳號驗證通知，預設保留")

        if c["dual_purpose_warning"]:
            notes.append("⚠ 共用通知帳號：僅可單筆退訂，禁止整域自動歸檔")

        annotated.append({
            **{k: v for k, v in c.items() if k != "items_ref"},
            "tier": tier,
            "ai_recommendation": ai_rec,
            "semantic_sub_split": sub_split,
            "ai_notes": notes,
        })
    return annotated

def compile_human_plan(evaluated: list[tuple[dict, dict, str]], annotated_cards: list[dict], human_choices: dict[str, str]) -> dict:
    """Compiles deterministic Auto-Pass + Human-Approved Cards into a signed delta plan."""
    block_ids = {e["id"] for e, v, _ in evaluated if v["kind"] == "Block"}
    auto_pass_ids = [e["id"] for e, v, _ in evaluated if v["kind"] == "Pass"]

    human_approved_ids = []
    kept_ids = []
    for c in annotated_cards:
        decision = human_choices.get(c["card_id"], "KEEP")
        if decision == "ARCHIVE_ALL":
            human_approved_ids.extend(c["message_ids"])
        elif decision == "ARCHIVE_DECLINED_ONLY" and c["semantic_sub_split"]:
            human_approved_ids.extend(c["semantic_sub_split"]["declined_or_closed"])
            kept_ids.extend(c["semantic_sub_split"]["active_or_multilingual"])
        else:
            kept_ids.extend(c["message_ids"])

    to_move = sorted(set(auto_pass_ids + human_approved_ids))
    # Fail-Closed invariant: NEVER touch any Block ID
    assert not (set(to_move) & block_ids), "INVARIANT VIOLATION: Block item in move plan!"

    ops = [{"message_id": mid, "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"]} for mid in to_move]
    plan_body = {"stage": "Finalized", "dry_run_required": True, "ops": ops}
    plan_hash = hashlib.sha256(json.dumps(plan_body, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return {
        "plan_hash": plan_hash,
        "total_emails": len(evaluated),
        "auto_pass_count": len(auto_pass_ids),
        "human_batch_approved_count": len(human_approved_ids),
        "protected_block_count": len(block_ids),
        "human_kept_count": len(kept_ids),
        "total_cleaned": len(to_move),
        "block_overlap_check": "PASS (0 overlap)",
    }

def main():
    evaluated = []
    for e in base.REAL_CORPUS:
        v = evaluate_tight_core(e)
        b = base.classify_bucket(e, v)
        evaluated.append((e, v, b))

    counts = Counter(v["kind"] for _, v, _ in evaluated)
    cards = build_decision_cards(evaluated)
    annotated = ai_assist_annotate(cards)

    print("=== STAGE 1: TIGHTENED CORE (43 Real Gmail Samples) ===")
    print(f"Verdicts: {dict(counts)} | UNDECIDED compressed into {len(annotated)} Decision Cards")
    print("Auto-PASS (all explicit subject promos):")
    for e, v, _ in evaluated:
        if v["kind"] == "Pass":
            dp = "⚠ dual-purpose (no domain block)" if is_dual_purpose_risk(v["addr"], Counter()) else "promo-only candidate"
            print(f"  - {v['addr']:35s} | {e['subject'][:42]} [{dp}]")

    print("\n=== STAGE 2: AI-ANNOTATED DECISION QUEUE (For Human + AI Review) ===")
    for tier in ("TIER_1_BATCH_ARCHIVE", "TIER_2_SEMANTIC_SPLIT", "TIER_3_KEEP_OR_INSPECT"):
        tier_cards = [c for c in annotated if c["tier"] == tier]
        print(f"\n[{tier}] ({len(tier_cards)} cards, {sum(c['count'] for c in tier_cards)} emails)")
        for c in tier_cards:
            print(f"  {c['card_id']} | {c['bucket']:22s} | {c['sender']:38s} | n={c['count']} ({c['year_span']}) | rec={c['ai_recommendation']}")
            print(f"          sample: {c['sample_subjects'][0]}")
            print(f"          notes : {' ; '.join(c['ai_notes'])}")

    # Stage 3: Simulate Human Batch Decisions (just 10 quick card ticks instead of reading 43 emails)
    human_choices = {}
    for c in annotated:
        if c["bucket"] in ("social_digest", "hr_matching_digest"):
            human_choices[c["card_id"]] = "ARCHIVE_ALL"
        elif c["bucket"] == "content_newsletter" and c["sender"] in ("newsletter@fans.formula1.com", "edx@news.edx.org", "nike@official.nike.com"):
            human_choices[c["card_id"]] = "ARCHIVE_ALL"
        elif c["bucket"] == "hr_applicant_reply":
            human_choices[c["card_id"]] = "ARCHIVE_DECLINED_ONLY"
        else:
            human_choices[c["card_id"]] = "KEEP"

    plan = compile_human_plan(evaluated, annotated, human_choices)
    print("\n=== STAGE 3: SIGNED DELTA CLEANUP PLAN (After Human Batch Decisions) ===")
    print(json.dumps(plan, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
