#!/usr/bin/env python3
"""Disposable prototype verifying the 3 Gmail Adapter <-> Core seam contracts.

Demonstrates BEFORE (current gmail_local_adapter.py behavior) vs AFTER (proposed
seam contracts) using the REAL compiled Rust `zhiyimail-core` binary + Python
`hygiene_rules`:

  Seam 1 (MIME Body & Fail-Closed Truncation):
    - HTML-only email fallback (strips <script>/<style> via stdlib html.parser)
    - No silent upstream [:8000] truncation; >64KB reaches Rust Gate 1 honestly
  Seam 2 (Sent-Thread Reply Anchor):
    - Injecting `sent_thread_ids` so `in:inbox` scans still protect threads
      the user replied to (whose SENT message is outside INBOX)
  Seam 3 (True Write-Ahead Log + Dynamic Custom Label Resolution):
    - Resolves ALL custom labels (e.g. Zhiyi-ToDelete AND Zhiyi-SpamTrash)
    - Appends & flushes JSONL WAL per-operation (survives mid-batch 429/crash)
    - Idempotent reverse rollback restores exact original labels
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "adapters"))
sys.path.insert(0, str(ROOT / "py工作" / "hygiene_rules"))
sys.path.insert(0, str(ROOT / "py工作" / "mail_shell"))

import gmail_local_adapter as old_adapter  # noqa: E402
import hygiene_rules as hr  # noqa: E402
import mail_shell as ms  # noqa: E402

SYSTEM_LABELS = {
    "INBOX", "SPAM", "TRASH", "UNREAD", "STARRED", "IMPORTANT", "SENT", "DRAFT",
    "CATEGORY_PERSONAL", "CATEGORY_SOCIAL", "CATEGORY_PROMOTIONS",
    "CATEGORY_UPDATES", "CATEGORY_FORUMS",
}


# ============================================================================
# Seam 1: Pure-stdlib HTML-to-Text + Honest Body Extraction (No Silent Cut)
# ============================================================================

class _VisibleTextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip_depth += 1
        elif t in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4"):
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self._chunks.append(text)

    def get_text(self) -> str:
        return "\n".join(self._chunks)


def html_to_plain_text(html_str: str) -> str:
    parser = _VisibleTextHTMLParser()
    parser.feed(html_str)
    parser.close()
    return parser.get_text()


def _decode_b64url(data: str) -> tuple[str, bool]:
    try:
        # Pad if Gmail omits trailing '='
        pad = "=" * (-len(data) % 4)
        raw = base64.urlsafe_b64decode((data + pad).encode("ascii"))
        return raw.decode("utf-8", errors="replace"), True
    except Exception:
        return "", False


def extract_body_and_attachments_v2(payload: dict[str, Any]) -> tuple[str, list[str], bool]:
    """Extract plain text with HTML fallback and honest decode-failure flag.

    Never silently truncates at 8000 chars; leaves 64KB truncation detection
    to Rust `mail_triage::truncate_utf8_bytes` -> Gate 1 `body_truncated`.
    """
    plain_parts: list[str] = []
    html_parts: list[str] = []
    exts: list[str] = []
    decode_failed = False

    def walk(part: dict[str, Any]) -> None:
        nonlocal decode_failed
        filename = part.get("filename") or ""
        if filename and "." in filename:
            exts.append("." + filename.rsplit(".", 1)[-1].lower())
        mime = (part.get("mimeType") or "").lower()
        body_data = (part.get("body") or {}).get("data")
        if body_data and mime == "text/plain":
            txt, ok = _decode_b64url(body_data)
            if ok:
                plain_parts.append(txt)
            else:
                decode_failed = True
        elif body_data and mime == "text/html":
            txt, ok = _decode_b64url(body_data)
            if ok:
                html_parts.append(txt)
            else:
                decode_failed = True
        for sub in part.get("parts") or []:
            walk(sub)

    walk(payload)
    if plain_parts:
        text = "\n".join(plain_parts)
    elif html_parts:
        text = "\n".join(html_to_plain_text(h) for h in html_parts)
    else:
        text = ""
    return text, sorted(set(exts)), decode_failed


# ============================================================================
# Seam 2: Gmail Normalization with `sent_thread_ids` Anchor
# ============================================================================

def gmail_message_to_core_v2(
    msg: dict[str, Any],
    now_utc: datetime,
    sent_thread_ids: set[str],
) -> dict[str, Any]:
    payload = msg.get("payload") or {}
    headers = old_adapter._header_map(payload.get("headers") or [])
    labels = list(msg.get("labelIds") or [])
    body_text, exts, decode_failed = extract_body_and_attachments_v2(payload)
    if not body_text.strip() and not decode_failed:
        body_text = msg.get("snippet") or ""

    unsub_raw = headers.get("list-unsubscribe", "").strip()
    unsub_url = ""
    if "<" in unsub_raw and ">" in unsub_raw:
        # Pick first valid https:// or mailto: target across multi-target header
        candidates = []
        for seg in unsub_raw.split(","):
            seg = seg.strip()
            if seg.startswith("<") and ">" in seg:
                candidates.append(seg.split(">", 1)[0][1:].strip())
        for cand in candidates:
            if hr.validate_unsubscribe_target(cand):
                unsub_url = cand
                break
        if not unsub_url and candidates:
            unsub_url = candidates[0]
    else:
        unsub_url = unsub_raw

    precedence = headers.get("precedence", "").lower()
    auto_submitted = headers.get("auto-submitted", "").lower()
    is_bulk = bool(
        unsub_raw
        or precedence in ("bulk", "list", "junk")
        or (auto_submitted and auto_submitted != "no")
        or "CATEGORY_PROMOTIONS" in labels
        or "CATEGORY_SOCIAL" in labels
    )
    year, age_days = old_adapter._parse_date_and_age(
        msg.get("internalDate"), headers.get("date", ""), now_utc
    )
    thread_id = msg.get("threadId", "")
    user_replied = ("SENT" in labels) or (bool(thread_id) and thread_id in sent_thread_ids)

    return {
        "message_id": msg["id"],
        "thread_id": thread_id,
        "from_raw": headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "body_raw": body_text,
        "labels": labels,
        "attachment_exts": exts,
        "in_spam": "SPAM" in labels,
        "is_starred": "STARRED" in labels,
        "user_replied": user_replied,
        "has_list_unsubscribe": bool(unsub_raw),
        "is_bulk_auto": is_bulk,
        "auth_status": old_adapter._parse_auth_status(headers.get("authentication-results", "")),
        "age_days": age_days,
        "parse_error": False,
        "body_extraction_failed": decode_failed,
        "year": year,
        "unsubscribe_url": unsub_url,
    }


# ============================================================================
# Seam 3: True Write-Ahead Log (JSONL) + Dynamic Label Resolution
# ============================================================================

class FakeGmailService:
    """In-memory Gmail API double that enforces real label IDs and can inject 429."""

    def __init__(self, mailbox: dict[str, set[str]], fail_on_call: int | None = None) -> None:
        self.mailbox = {mid: set(lbs) for mid, lbs in mailbox.items()}
        self.labels: dict[str, str] = {}  # name -> Label_N
        self.fail_on_call = fail_on_call
        self.modify_calls = 0

    def ensure_label_id(self, name: str) -> str:
        if name not in self.labels:
            self.labels[name] = f"Label_{len(self.labels) + 1}_{name}"
        return self.labels[name]

    def modify(self, message_id: str, add_ids: list[str], remove_ids: list[str]) -> None:
        self.modify_calls += 1
        if self.fail_on_call is not None and self.modify_calls == self.fail_on_call:
            raise RuntimeError("HttpError 429: User-rate limit exceeded")
        valid_ids = SYSTEM_LABELS | set(self.labels.values())
        for lb in add_ids + remove_ids:
            if lb not in valid_ids:
                raise ValueError(f"HttpError 400: Invalid label: {lb}")
        self.mailbox[message_id] = (self.mailbox[message_id] - set(remove_ids)) | set(add_ids)


def resolve_all_custom_labels(service: FakeGmailService, ops: list[dict[str, Any]]) -> dict[str, str]:
    custom_names: set[str] = set()
    for op in ops:
        for lb in op.get("add_labels", []) + op.get("remove_labels", []):
            if lb not in SYSTEM_LABELS:
                custom_names.add(lb)
    return {name: service.ensure_label_id(name) for name in sorted(custom_names)}


def _append_wal(wal_path: Path, record: dict[str, Any]) -> None:
    with wal_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def apply_with_true_wal(
    service: FakeGmailService,
    plan: dict[str, Any],
    wal_path: Path,
) -> tuple[int, str | None]:
    if not hr.verify_plan_hash(plan) or not ms.verify_plan_ready(plan):
        raise ValueError("Plan verification failed")

    ops = plan["operations"]
    label_map = resolve_all_custom_labels(service, ops)
    applied = 0

    for op in ops:
        add_ids = [label_map.get(lb, lb) for lb in op["add_labels"]]
        rem_ids = [label_map.get(lb, lb) for lb in op["remove_labels"]]
        entry_base = {
            "plan_hash": plan["plan_hash"],
            "message_id": op["message_id"],
            "added": add_ids,
            "removed": rem_ids,
        }
        # 1) Write-AHEAD before mutating remote mailbox
        _append_wal(wal_path, {**entry_base, "status": "PENDING"})
        try:
            service.modify(op["message_id"], add_ids, rem_ids)
        except Exception as exc:
            _append_wal(wal_path, {**entry_base, "status": "FAILED", "error": str(exc)})
            return applied, str(exc)
        # 2) Mark APPLIED immediately after remote mutation
        _append_wal(wal_path, {**entry_base, "status": "APPLIED"})
        applied += 1

    return applied, None


def rollback_from_true_wal(service: FakeGmailService, wal_path: Path) -> int:
    rows = [
        json.loads(line)
        for line in wal_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    # Collect messages that reached APPLIED (or unconfirmed PENDING without FAILED)
    failed_mids = {r["message_id"] for r in rows if r["status"] == "FAILED"}
    to_revert: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in reversed(rows):
        mid = r["message_id"]
        if mid in seen:
            continue
        if r["status"] == "APPLIED" or (r["status"] == "PENDING" and mid not in failed_mids):
            seen.add(mid)
            to_revert.append(r)

    reverted = 0
    for r in to_revert:
        service.modify(r["message_id"], r["removed"], r["added"])
        _append_wal(wal_path, {"message_id": r["message_id"], "status": "ROLLED_BACK"})
        reverted += 1
    return reverted


# ============================================================================
# Synthetic Real-World Gmail Fixture + End-to-End Comparison
# ============================================================================

def _b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("ascii")


def make_gmail_msg(
    mid: str,
    tid: str,
    from_hdr: str,
    subject: str,
    labels: list[str],
    payload: dict[str, Any],
    snippet: str = "",
    unsub: str = "<https://unsub.shop.example.com/optout>",
) -> dict[str, Any]:
    headers = [
        {"name": "From", "value": from_hdr},
        {"name": "Subject", "value": subject},
        {"name": "Authentication-Results", "value": "mx.google.com; spf=pass; dkim=pass; dmarc=pass"},
    ]
    if unsub:
        headers.append({"name": "List-Unsubscribe", "value": unsub})
    full_payload = dict(payload)
    full_payload["headers"] = headers
    return {
        "id": mid,
        "threadId": tid,
        "labelIds": labels,
        "internalDate": str(int(datetime(2024, 6, 1, tzinfo=timezone.utc).timestamp() * 1000)),
        "snippet": snippet,
        "payload": full_payload,
    }


def main() -> int:
    core_bin = old_adapter.resolve_core_binary(None)
    now_utc = datetime(2026, 12, 13, tzinfo=timezone.utc)

    # Case 1: HTML-only email with promo subject, but invoice/charge hidden in HTML body
    html_invoice = (
        "<html><head><style>.x{color:red}</style></head><body>"
        "<div>限時優惠活動感謝參與</div>"
        + ("<p>活動詳情說明段落。</p>" * 25)
        + "<p>本次消費已開立電子發票，實際支付 NT$ 1,280 刷卡消費成功。</p>"
        "</body></html>"
    )
    msg_html_invoice = make_gmail_msg(
        mid="g001_html_invoice",
        tid="t001",
        from_hdr="Shop Mall <promo@mall.example.com>",
        subject="限時優惠！您的會員好禮",
        labels=["INBOX", "CATEGORY_PROMOTIONS"],
        snippet="限時優惠活動感謝參與 活動詳情說明段落...",
        payload={"mimeType": "text/html", "body": {"data": _b64(html_invoice)}},
    )

    # Case 2: >64KB promotional email with hidden legal/tax clause near the end
    huge_text = ("限時特賣全館折扣！\n" * 4000) + "\n附註：年度報稅憑證與合約條款。"
    msg_huge = make_gmail_msg(
        mid="g002_huge_64kb",
        tid="t002",
        from_hdr="Mega Store <deals@mega.example.com>",
        subject="年度限時折扣 50% off",
        labels=["INBOX", "CATEGORY_PROMOTIONS"],
        payload={"mimeType": "text/plain", "body": {"data": _b64(huge_text)}},
    )

    # Case 3: Promo email in INBOX that user replied to (SENT message is outside INBOX)
    msg_replied = make_gmail_msg(
        mid="g003_user_replied",
        tid="t_replied_99",
        from_hdr="Vendor Promo <campaign@vendor.example.com>",
        subject="會員限時優惠專案",
        labels=["INBOX", "CATEGORY_PROMOTIONS"],
        payload={"mimeType": "text/plain", "body": {"data": _b64("限時優惠折價活動歡迎洽詢。")}},
    )

    # Case 4: Genuine pure promo (should remain Pass)
    msg_pure_promo = make_gmail_msg(
        mid="g004_pure_promo",
        tid="t004",
        from_hdr="Pure Promo <deals@purepromo.example.com>",
        subject="週末限定優惠 30% off",
        labels=["INBOX", "CATEGORY_PROMOTIONS", "User/Promo"],
        payload={"mimeType": "text/plain", "body": {"data": _b64("全館免運折扣中。")}},
    )

    # Case 5: Ordinary spam (channels to SpamConfirmTrash -> Zhiyi-SpamTrash)
    msg_spam = make_gmail_msg(
        mid="g005_spam",
        tid="t005",
        from_hdr="Spammer <x@spam.example.net>",
        subject="Win a free prize now",
        labels=["SPAM"],
        payload={"mimeType": "text/plain", "body": {"data": _b64("Click here to claim prize.")}},
        unsub="",
    )

    raw_msgs = [msg_html_invoice, msg_huge, msg_replied, msg_pure_promo, msg_spam]
    sent_thread_ids = {"t_replied_99"}

    # --- Run OLD adapter -> Real Rust Core ---
    old_emails = [old_adapter.gmail_message_to_core(m, now_utc) for m in raw_msgs]
    old_res = ms.invoke_rust_core(core_bin, ms.build_core_payload([old_emails], [], True, 30))
    old_by_id = {r["message_id"]: r for r in old_res["records"]}

    # --- Run NEW seam prototype -> Real Rust Core ---
    new_emails = [gmail_message_to_core_v2(m, now_utc, sent_thread_ids) for m in raw_msgs]
    new_res = ms.invoke_rust_core(core_bin, ms.build_core_payload([new_emails], [], True, 30))
    new_by_id = {r["message_id"]: r for r in new_res["records"]}

    print("=== Seam 1 & Seam 2: Real Rust zhiyimail-core Verdict Comparison ===")
    for mid in ["g001_html_invoice", "g002_huge_64kb", "g003_user_replied", "g004_pure_promo", "g005_spam"]:
        o, n = old_by_id[mid], new_by_id[mid]
        print(
            f"  {mid:18s} | OLD: {o['kind']:9s} ({o['rule_id']:24s}) "
            f"-> NEW: {n['kind']:9s} ({n['rule_id']})"
        )

    assert old_by_id["g001_html_invoice"]["kind"] == "Pass", "expected old adapter False-PASS"
    assert new_by_id["g001_html_invoice"]["kind"] == "Block"
    assert old_by_id["g002_huge_64kb"]["kind"] == "Pass", "expected old adapter silent-cut False-PASS"
    assert new_by_id["g002_huge_64kb"]["kind"] == "Undecided"
    assert new_by_id["g002_huge_64kb"]["rule_id"] == "integrity.body_truncated"
    assert old_by_id["g003_user_replied"]["kind"] == "Pass", "expected old adapter missed reply False-PASS"
    assert new_by_id["g003_user_replied"]["kind"] == "Block"
    assert new_by_id["g003_user_replied"]["rule_id"] == "hard.user_replied"
    assert new_by_id["g004_pure_promo"]["kind"] == "Pass"
    assert new_by_id["g005_spam"]["channel"] == "SpamConfirmTrash"

    # --- Seam 3: True WAL + Dynamic Custom Label Resolution + Mid-Batch 429 Crash ---
    print("\n=== Seam 3: True WAL + Dynamic Label IDs + Mid-Batch 429 Recovery ===")
    # Build a real SHA-256 signed cleanup plan containing Zhiyi-ToDelete AND Zhiyi-SpamTrash
    # Add a 3rd Pass item so call #3 triggers a simulated 429 mid-batch
    extra_pass = dict(new_by_id["g004_pure_promo"], message_id="g006_pure_promo_2")
    plan = hr.build_cleanup_plan(
        new_res["stage"], new_res["scan_complete"], new_res["records"] + [extra_pass], []
    )
    print(f"  Plan ops ({plan['operation_count']}): {[(o['message_id'], o['add_labels']) for o in plan['operations']]}")

    initial_mailbox = {
        "g004_pure_promo": {"INBOX", "CATEGORY_PROMOTIONS", "User/Promo"},
        "g005_spam": {"SPAM"},
        "g006_pure_promo_2": {"INBOX", "User/KeepTag"},
    }
    svc = FakeGmailService(initial_mailbox, fail_on_call=3)

    with tempfile.TemporaryDirectory() as tmp:
        wal_path = Path(tmp) / "cleanup_plan.wal.jsonl"
        applied, err = apply_with_true_wal(svc, plan, wal_path)
        print(f"  Mid-batch crash simulation -> applied={applied}, error={err}")
        print(f"  Resolved custom labels: {svc.labels}")
        print(f"  Mailbox right after crash: {svc.mailbox}")
        assert applied == 2 and err and "429" in err
        assert "Zhiyi-ToDelete" in svc.labels and "Zhiyi-SpamTrash" in svc.labels
        assert wal_path.is_file()

        # Clear fault and rollback from JSONL WAL
        svc.fail_on_call = None
        reverted = rollback_from_true_wal(svc, wal_path)
        print(f"  Rollback reverted={reverted} -> Mailbox restored: {svc.mailbox}")
        assert reverted == 2
        assert svc.mailbox == initial_mailbox

    print("\nALL 3 SEAM PROTOTYPE CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
