#!/usr/bin/env python3
"""Zero-dependency IMAP 5-verb CLI adapter for zhiyimail v1.3.

Works with Gmail (16-char App Password, zero Google Cloud Console setup) as well
as any standard IMAP provider (iCloud, Yahoo, Fastmail, etc.).

Delegates ALL pure logic to managed Zhiyi units:
  - `big_map`       : Layer 1 MAP_ONLY resumable Big Map, SUBS & RESCUE reports
  - `gmail_seam`    : HTML-to-plain fallback, multi-target unsubscribe picker,
                      authoritative JSONL WAL state machine
  - `hygiene_rules` : Decision Cards, recommendations, SHA-256 cleanup plan
  - `mail_shell`    : Compiled Rust `zhiyimail-core` invocation & plan verification

Credentials (never committed; .env.local is gitignored):
  Env vars or `.env.local` in project root:
    GMAIL_USER=you@gmail.com
    GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
    IMAP_HOST=imap.gmail.com   # optional, default imap.gmail.com
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from email.header import decode_header
from email.utils import parsedate_to_datetime
import getpass
import imaplib
imaplib._MAXLINE = 10_000_000  # Support 200,000+ message UID SEARCH responses
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py工作" / "big_map"))
sys.path.insert(0, str(ROOT / "py工作" / "gmail_seam"))
sys.path.insert(0, str(ROOT / "py工作" / "hygiene_rules"))
sys.path.insert(0, str(ROOT / "py工作" / "mail_shell"))

import big_map as bm  # noqa: E402
import gmail_seam as gs  # noqa: E402
import hygiene_rules as hr  # noqa: E402
import mail_shell as ms  # noqa: E402

HEADER_FETCH_FIELDS = (
    "FROM SUBJECT DATE LIST-UNSUBSCRIBE AUTHENTICATION-RESULTS "
    "PRECEDENCE AUTO-SUBMITTED LIST-ID"
)


def resolve_core_binary(explicit_path: str | None) -> str:
    if explicit_path:
        path = Path(explicit_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"找不到 zhiyimail-core 執行檔：{path}")
        return str(path)
    for cand in (ROOT / "target" / "release" / "zhiyimail-core.exe", ROOT / "target" / "release" / "zhiyimail-core"):
        if cand.is_file():
            return str(cand.resolve())
    raise FileNotFoundError("尚未編譯 zhiyimail-core，請先執行：cargo build --release")


CREDENTIALS_FILE = Path.home() / ".config" / "zhiyimail" / "credentials.env"
DEFAULT_OUT_DIR = str(ROOT / "out")


def load_imap_credentials() -> tuple[str, str, str]:
    """Load IMAP host/user/password from env vars, ~/.config/zhiyimail/credentials.env, .env.local, or prompt."""
    file_env: dict[str, str] = {}
    for env_file in (ROOT / ".env.local", CREDENTIALS_FILE):
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    file_env[k.strip()] = v.strip().strip('"').strip("'")

    def _get(*keys: str, default: str = "") -> str:
        for k in keys:
            val = os.environ.get(k) or file_env.get(k)
            if val:
                return val
        return default

    host = _get("IMAP_HOST", default="imap.gmail.com")
    user = _get("GMAIL_USER", "IMAP_USER")
    password = _get("GMAIL_APP_PASSWORD", "IMAP_PASSWORD")
    if not user:
        user = input("Gmail / IMAP 帳號（含 @gmail.com）：").strip()
    if not password:
        password = getpass.getpass("16 碼應用程式密碼（輸入時不顯示）：").strip()
    password = password.replace(" ", "")
    return host, user, password


def cmd_login(args: argparse.Namespace) -> int:
    """Authenticate once against IMAP and persist chmod-600 credentials for future CLI & AI runs."""
    host = (args.host or "imap.gmail.com").strip()
    user = (args.user or "").strip() or input("Gmail / IMAP 帳號（含 @gmail.com）：").strip()
    password = getpass.getpass("16 碼應用程式密碼（輸入時不顯示）：").strip().replace(" ", "")
    print(f"正在驗證 {user} @ {host} ...")
    try:
        conn = connect_imap(host, user, password)
        conn.select("INBOX", readonly=True)
        conn.logout()
    except Exception as exc:
        print(f"登入失敗：{exc}", file=sys.stderr)
        return 1

    CREDENTIALS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CREDENTIALS_FILE.write_text(
        f"IMAP_HOST={host}\nGMAIL_USER={user}\nGMAIL_APP_PASSWORD={password}\n",
        encoding="utf-8",
    )
    os.chmod(CREDENTIALS_FILE, 0o600)
    print(f"登入成功！已安全儲存憑證至 {CREDENTIALS_FILE}（權限 600）。")
    print("之後不管是你或 AI，直接執行 `zhiyimail overview` 即可，不需再重打密碼。")
    return 0


def connect_imap(host: str, user: str, password: str) -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL(host, 993)
    conn.login(user, password)
    return conn


def _decode_mime_header(raw: str | None) -> str:
    if not raw:
        return ""
    parts: list[str] = []
    for chunk, enc in decode_header(raw):
        if isinstance(chunk, bytes):
            try:
                parts.append(chunk.decode(enc or "utf-8", errors="replace"))
            except LookupError:
                parts.append(chunk.decode("utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def _parse_imap_meta_line(meta_bytes: bytes) -> tuple[str, str, list[str], bool]:
    """Extract UID, X-GM-THRID, Gmail labels, and starred flag from IMAP FETCH metadata."""
    text = meta_bytes.decode("utf-8", errors="replace")
    uid_m = re.search(r"\bUID\s+(\d+)", text)
    thrid_m = re.search(r"X-GM-THRID\s+(\d+)", text)
    flags_m = re.search(r"FLAGS\s+\(([^)]*)\)", text)
    labels_m = re.search(r"X-GM-LABELS\s+\(([^)]*)\)", text)
    uid = uid_m.group(1) if uid_m else ""
    thrid = thrid_m.group(1) if thrid_m else ""
    flags = flags_m.group(1) if flags_m else ""
    is_starred = "\\Flagged" in flags
    labels: list[str] = []
    if labels_m:
        raw_lbs = labels_m.group(1)
        for tok in re.findall(r'"[^"]*"|\S+', raw_lbs):
            tok = tok.strip('"')
            if tok == "\\Inbox":
                labels.append("INBOX")
            elif tok == "\\Sent":
                labels.append("SENT")
            elif tok == "\\Draft":
                labels.append("DRAFT")
            elif tok == "\\Junk" or tok == "\\Spam":
                labels.append("SPAM")
            elif tok == "\\Trash":
                labels.append("TRASH")
            elif tok == "\\Starred":
                labels.append("STARRED")
                is_starred = True
            else:
                labels.append(tok)
    if is_starred and "STARRED" not in labels:
        labels.append("STARRED")
    return uid, thrid, labels, is_starred


def _parse_date_year_age(date_hdr: str, now_utc: datetime) -> tuple[int, int]:
    if not date_hdr:
        return now_utc.year, 0
    try:
        dt = parsedate_to_datetime(date_hdr)
        dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.year, max(0, (now_utc - dt).days)
    except Exception:
        return now_utc.year, 0


def _parse_auth_status(auth_raw: str) -> str:
    low = (auth_raw or "").lower()
    if "spf=fail" in low or "dkim=fail" in low or "dmarc=fail" in low:
        return "fail"
    if "=pass" in low:
        return "pass"
    return "unknown"


def _extract_email_body_and_exts(msg: Any) -> tuple[str, list[str], bool]:
    """Extract plain text with HTML fallback via managed `gmail_seam.html_to_plain_text`.

    Never silently truncates long bodies; leaves 64KB boundary to Rust Gate 1.
    """
    plain_parts: list[str] = []
    html_parts: list[str] = []
    exts: set[str] = set()
    failed = False

    for part in msg.walk():
        fname = _decode_mime_header(part.get_filename())
        if fname and "." in fname:
            exts.add("." + fname.rsplit(".", 1)[1].lower())
        if part.is_multipart():
            continue
        ctype = (part.get_content_type() or "").lower()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            raw_bytes = part.get_payload(decode=True)
            if raw_bytes is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                text = raw_bytes.decode(charset, errors="replace")
            except LookupError:
                text = raw_bytes.decode("utf-8", errors="replace")
            if ctype == "text/plain":
                if text.strip():
                    plain_parts.append(text)
            else:
                if text.strip():
                    html_parts.append(text)
        except Exception:
            failed = True

    if plain_parts:
        body = "\n".join(plain_parts)
    elif html_parts:
        body = "\n".join(gs.html_to_plain_text(h) for h in html_parts)
    else:
        body = ""
    return body, sorted(exts), failed


def _rfc822_to_core_email(
    uid: str,
    thrid: str,
    labels: list[str],
    is_starred: bool,
    raw_bytes: bytes,
    now_utc: datetime,
    sent_threads: set[str],
    in_spam: bool = False,
) -> dict[str, Any]:
    msg = message_from_bytes(raw_bytes)
    from_raw = _decode_mime_header(msg.get("From", ""))
    subject = _decode_mime_header(msg.get("Subject", ""))
    unsub_raw = msg.get("List-Unsubscribe", "") or ""
    auth_raw = msg.get("Authentication-Results", "") or ""
    prec = (msg.get("Precedence", "") or "").lower()
    auto_sub = (msg.get("Auto-Submitted", "") or "").lower()
    year, age_days = _parse_date_year_age(msg.get("Date", "") or "", now_utc)
    body_text, exts, failed = _extract_email_body_and_exts(msg)

    is_bulk = bool(
        unsub_raw
        or msg.get("List-Id")
        or prec in ("bulk", "list", "junk")
        or (auto_sub and auto_sub != "no")
    )
    user_replied = ("SENT" in labels) or (bool(thrid) and thrid in sent_threads)
    return {
        "message_id": f"imap:{uid}",
        "thread_id": thrid or f"imap_t:{uid}",
        "from_raw": from_raw,
        "subject": subject,
        "body_raw": body_text,
        "labels": labels or ["INBOX"],
        "attachment_exts": exts,
        "in_spam": in_spam or ("SPAM" in labels),
        "is_starred": is_starred,
        "user_replied": user_replied,
        "has_list_unsubscribe": bool(unsub_raw),
        "is_bulk_auto": is_bulk,
        "auth_status": _parse_auth_status(auth_raw),
        "age_days": age_days,
        "parse_error": False,
        "body_extraction_failed": failed,
        "year": year,
        "unsubscribe_url": gs.pick_unsubscribe_url(unsub_raw),
    }


def _select_mailbox_any(conn: imaplib.IMAP4_SSL, candidates: list[str], readonly: bool = True) -> str | None:
    for name in candidates:
        quoted = f'"{name}"' if " " in name or "[" in name else name
        status, _ = conn.select(quoted, readonly=readonly)
        if status == "OK":
            return name
    return None


def _search_uids(conn: imaplib.IMAP4_SSL, query: str, is_gmail: bool) -> list[str]:
    q = (query or "").strip()
    if not q or q.lower() in ("all", "in:inbox"):
        status, data = conn.uid("SEARCH", None, "ALL")
    elif is_gmail:
        # Use Gmail's native X-GM-RAW so standard Gmail queries (`from:x older_than:2y`) work natively!
        escaped = q.replace('"', '\\"')
        status, data = conn.uid("SEARCH", None, "X-GM-RAW", f'"{escaped}"')
    else:
        status, data = conn.uid("SEARCH", None, "ALL")
    if status != "OK" or not data or not data[0]:
        return []
    return [tok.decode("ascii") for tok in data[0].split()]


def _collect_sent_threads_imap(conn: imaplib.IMAP4_SSL, max_sent: int) -> set[str]:
    sent_box = _select_mailbox_any(conn, ["[Gmail]/Sent Mail", "[Gmail]/寄件備份", "Sent", "Sent Messages"], readonly=True)
    if not sent_box:
        return set()
    status, data = conn.uid("SEARCH", None, "ALL")
    if status != "OK" or not data or not data[0]:
        return set()
    uids = [tok.decode("ascii") for tok in data[0].split()][-max_sent:]
    thrids: set[str] = set()
    for start in range(0, len(uids), 200):
        chunk = ",".join(uids[start : start + 200])
        st, resp = conn.uid("FETCH", chunk, "(X-GM-THRID)")
        if st != "OK":
            break
        for item in resp:
            if isinstance(item, bytes):
                m = re.search(r"X-GM-THRID\s+(\d+)", item.decode("utf-8", errors="replace"))
                if m:
                    thrids.add(m.group(1))
    return thrids


# ============================================================================
# Verb 1: map — Fast Batch Metadata Big Map (MAP_ONLY, Resumable)
# ============================================================================

def cmd_map(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    slices_file = out_dir / "map_metadata.jsonl"
    ckpt_file = out_dir / "map_checkpoint.json"

    host, user, password = load_imap_credentials()
    is_gmail = "gmail" in host.lower()
    print(f"[1/2] 連線 IMAP（{host}，唯讀），建立 Big Map 查詢：{args.query}")
    conn = connect_imap(host, user, password)
    try:
        conn.select("INBOX", readonly=True)
        all_uids = _search_uids(conn, args.query, is_gmail)
        # Most recent first up to max_messages
        all_uids = list(reversed(all_uids))[: args.max_messages]
        done_ids: list[str] = []
        if ckpt_file.is_file():
            done_ids = json.loads(ckpt_file.read_text(encoding="utf-8")).get("done_ids") or []
        pending = bm.compute_pending_ids(all_uids, done_ids)
        print(f"  共 {len(all_uids)} 封（已完成 {len(done_ids)} 封，本次待掃 {len(pending)} 封）...")

        now_utc = datetime.now(timezone.utc)
        done_set = set(done_ids)
        fetch_spec = (
            f"(UID FLAGS X-GM-THRID X-GM-LABELS BODY.PEEK[HEADER.FIELDS ({HEADER_FETCH_FIELDS})])"
            if is_gmail
            else f"(UID FLAGS BODY.PEEK[HEADER.FIELDS ({HEADER_FETCH_FIELDS})])"
        )

        with slices_file.open("a", encoding="utf-8") as fh:
            for start in range(0, len(pending), args.slice_size):
                batch = pending[start : start + args.slice_size]
                st, resp = conn.uid("FETCH", ",".join(batch), fetch_spec)
                if st != "OK":
                    print(f"[WARN] IMAP FETCH 失敗（已存 checkpoint，重跑可續掃）", file=sys.stderr)
                    break
                for item in resp:
                    if not isinstance(item, tuple) or len(item) < 2:
                        continue
                    uid, thrid, labels, is_starred = _parse_imap_meta_line(item[0])
                    if not uid:
                        continue
                    norm = _rfc822_to_core_email(uid, thrid, labels or ["INBOX"], is_starred, item[1], now_utc, set())
                    row = bm.classify_metadata_row(norm, now_utc.year)
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                    done_set.add(uid)
                fh.flush()
                ckpt_file.write_text(
                    json.dumps({"done_ids": sorted(done_set), "total": len(all_uids)}, ensure_ascii=False),
                    encoding="utf-8",
                )
                print(f"  Big Map 進度：{len(done_set)}/{len(all_uids)} 封...")
    finally:
        try:
            conn.logout()
        except Exception:
            pass

    rows = [
        json.loads(line)
        for line in slices_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    summary = bm.build_big_map_summary(rows, len(all_uids), args.top_n)
    md = bm.render_big_map_markdown(summary)
    (out_dir / "big_map.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "BIG_MAP.md").write_text(md, encoding="utf-8")
    print(f"[2/2] Big Map 完成（MAP_ONLY，絕不刪信）：{out_dir / 'BIG_MAP.md'}")
    return 0


# ============================================================================
# Verb 2: subs — Subscriptions Summary from Big Map
# ============================================================================

def cmd_subs(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).expanduser().resolve()
    slices_file = out_dir / "map_metadata.jsonl"
    if not slices_file.is_file():
        print(f"錯誤：找不到 {slices_file}，請先執行 `map`。", file=sys.stderr)
        return 1
    rows = [
        json.loads(line)
        for line in slices_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    subs = bm.build_subscriptions_summary(rows)
    md = bm.render_subscriptions_markdown(subs)
    (out_dir / "subs.json").write_text(json.dumps(subs, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "SUBS.md").write_text(md, encoding="utf-8")
    print(f"已產出訂閱清單（共 {len(subs)} 筆）：{out_dir / 'SUBS.md'}")
    return 0


# ============================================================================
# Verb 3: rescue — Scan SPAM (+ optional TRASH) via Rust Core
# ============================================================================

def cmd_rescue(args: argparse.Namespace) -> int:
    core_bin = resolve_core_binary(args.core_bin)
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    host, user, password = load_imap_credentials()
    is_gmail = "gmail" in host.lower()
    now_utc = datetime.now(timezone.utc)

    print(f"[1/2] 連線 IMAP（{host}，唯讀），救援掃描 SPAM{' + TRASH' if args.include_trash else ''}...")
    conn = connect_imap(host, user, password)
    core_emails: list[dict[str, Any]] = []
    origin_folders: dict[str, str] = {}
    seen_ids: set[str] = set()
    try:
        folders_to_scan: list[tuple[str, list[str]]] = [
            ("SPAM", ["[Gmail]/Spam", "[Gmail]/垃圾郵件", "Junk", "Spam"]),
        ]
        if args.include_trash:
            folders_to_scan.append(("TRASH", ["[Gmail]/Trash", "[Gmail]/垃圾桶", "Trash"]))

        fetch_spec = "(UID FLAGS X-GM-THRID X-GM-LABELS BODY.PEEK[])" if is_gmail else "(UID FLAGS BODY.PEEK[])"
        for origin_tag, candidates in folders_to_scan:
            picked = _select_mailbox_any(conn, candidates, readonly=True)
            if not picked:
                continue
            st, data = conn.uid("SEARCH", None, "ALL")
            if st != "OK" or not data or not data[0]:
                continue
            uids = list(reversed([tok.decode("ascii") for tok in data[0].split()]))[: args.max_messages]
            print(f"  掃描 {picked}（{len(uids)} 封）...")
            for start in range(0, len(uids), 50):
                batch = uids[start : start + 50]
                fst, resp = conn.uid("FETCH", ",".join(batch), fetch_spec)
                if fst != "OK":
                    continue
                for item in resp:
                    if not isinstance(item, tuple) or len(item) < 2:
                        continue
                    uid, thrid, labels, is_starred = _parse_imap_meta_line(item[0])
                    mid = f"{origin_tag.lower()}:{uid}"
                    if not uid or mid in seen_ids:
                        continue
                    seen_ids.add(mid)
                    rec = _rfc822_to_core_email(uid, thrid, labels, is_starred, item[1], now_utc, set(), in_spam=True)
                    rec["message_id"] = mid
                    origin_folders[mid] = origin_tag
                    core_emails.append(rec)
    finally:
        try:
            conn.logout()
        except Exception:
            pass

    if not core_emails:
        md = bm.render_rescue_markdown([], {})
        (out_dir / "RESCUE.md").write_text(md, encoding="utf-8")
        print(f"[2/2] 查無垃圾信／垃圾桶信件：{out_dir / 'RESCUE.md'}")
        return 0

    res = ms.invoke_rust_core(core_bin, ms.build_core_payload([core_emails], [], True, 30))
    md = bm.render_rescue_markdown(res["records"], origin_folders)
    (out_dir / "rescue_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "RESCUE.md").write_text(md, encoding="utf-8")
    print(f"[2/2] 救援報表已輸出：{out_dir / 'RESCUE.md'}")
    return 0


# ============================================================================
# Verb 4: check — Full-Body Drill-Down + Decision Cards
# ============================================================================

def cmd_check(args: argparse.Namespace) -> int:
    core_bin = resolve_core_binary(args.core_bin)
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    host, user, password = load_imap_credentials()
    is_gmail = "gmail" in host.lower()
    now_utc = datetime.now(timezone.utc)

    print(f"[1/4] 連線 IMAP（{host}，唯讀），下鑽查詢：{args.query}")
    conn = connect_imap(host, user, password)
    slices: list[list[dict[str, Any]]] = []
    try:
        print(f"[2/4] 收集 SENT 討論串錨點（最多 {args.max_sent_threads} 封）...")
        sent_threads = _collect_sent_threads_imap(conn, args.max_sent_threads) if is_gmail else set()
        print(f"  已保護 {len(sent_threads)} 個曾回覆討論串。")

        conn.select("INBOX", readonly=True)
        uids = list(reversed(_search_uids(conn, args.query, is_gmail)))[: args.max_messages]
        print(f"[3/4] 找到 {len(uids)} 封，分批拉取全文（BODY.PEEK[]，不標已讀）...")
        if not uids:
            print("查無符合條件的信件。")
            return 0

        fetch_spec = "(UID FLAGS X-GM-THRID X-GM-LABELS BODY.PEEK[])" if is_gmail else "(UID FLAGS BODY.PEEK[])"
        for start in range(0, len(uids), args.slice_size):
            batch = uids[start : start + args.slice_size]
            st, resp = conn.uid("FETCH", ",".join(batch), fetch_spec)
            if st != "OK":
                continue
            cur: list[dict[str, Any]] = []
            for item in resp:
                if not isinstance(item, tuple) or len(item) < 2:
                    continue
                uid, thrid, labels, is_starred = _parse_imap_meta_line(item[0])
                if uid:
                    cur.append(_rfc822_to_core_email(uid, thrid, labels or ["INBOX"], is_starred, item[1], now_utc, sent_threads))
            if cur:
                slices.append(cur)
            print(f"  已讀取 {min(start + args.slice_size, len(uids))}/{len(uids)} 封...")
    finally:
        try:
            conn.logout()
        except Exception:
            pass

    print("[4/4] 呼叫 zhiyimail-core（Rust）與 hygiene_rules（Python）...")
    t0 = time.perf_counter()
    res = ms.invoke_rust_core(core_bin, ms.build_core_payload(slices, [], args.scan_complete, args.min_age_days))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    for r in res.get("records") or []:
        if r.get("year") is None:
            r["year"] = 0

    dom_ok = bm.is_domain_scope_complete(args.query, bool(res["scan_complete"]))
    rec = hr.build_hygiene_recommendations(res["stage"], dom_ok, res["records"], res["domain_stats"])
    cards = hr.build_decision_cards(res["records"], res["domain_stats"])
    (out_dir / "scan_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "decision_cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "recommendations.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")

    kinds = Counter(r["kind"] for r in res["records"])
    lines = [
        "# zhiyimail v1.3 下鑽嚴查與決策卡片（DECISIONS.md）",
        "",
        f"- **下鑽查詢**：`{args.query}`（整域規則封口：`{dom_ok}`）",
        f"- **檢查總數**：{len(res['records'])} 封（Rust 核心耗時 {elapsed_ms:.1f} ms）",
        f"- **最終判定**：`Block`（硬保護）={kinds.get('Block', 0)} ｜ `Pass`（可清理）={kinds.get('Pass', 0)} ｜ `Undecided`（決策卡片）={kinds.get('Undecided', 0)}",
        f"- **決策卡片總數**：{len(cards)} 張",
        "",
        "| 卡片 | 層級 | 分類 | 寄件人 | 封數 | 雙用途警示 | 樣本主旨 |",
        "| :--- | :--- | :--- | :--- | ---: | :---: | :--- |",
    ]
    for c in cards[:30]:
        warn = "⚠️" if c.get("dual_purpose_warning") else ""
        sample = (c.get("sample_subjects") or [""])[0].replace("|", "／")[:60]
        lines.append(f"| {c['card_id']} | {c['review_tier']} | {c['category']} | `{c['sender']}` | {c['count']} | {warn} | {sample} |")
    (out_dir / "DECISIONS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"完成！已輸出：{out_dir / 'DECISIONS.md'}")
    return 0


def cmd_overview(args: argparse.Namespace) -> int:
    """One-command full read-only overview: map -> subs -> rescue."""
    rc_map = cmd_map(argparse.Namespace(
        query=args.query,
        max_messages=args.max_messages,
        slice_size=args.slice_size,
        top_n=args.top_n,
        out_dir=args.out_dir,
    ))
    if rc_map != 0:
        return rc_map
    rc_subs = cmd_subs(argparse.Namespace(out_dir=args.out_dir))
    if rc_subs != 0:
        return rc_subs
    rc_res = cmd_rescue(argparse.Namespace(
        max_messages=args.rescue_max,
        include_trash=True,
        core_bin=args.core_bin,
        out_dir=args.out_dir,
    ))
    if rc_res != 0:
        return rc_res
    out_dir = Path(args.out_dir).expanduser().resolve()
    print("\n=== Overview 完成（完全唯讀，未改動信箱）===")
    print(f"  1. 全域地圖：{out_dir / 'BIG_MAP.md'}")
    print(f"  2. 訂閱清單：{out_dir / 'SUBS.md'}")
    print(f"  3. 垃圾救援：{out_dir / 'RESCUE.md'}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).expanduser().resolve()
    res = json.loads((out_dir / "scan_result.json").read_text(encoding="utf-8"))
    cards = json.loads((out_dir / "decision_cards.json").read_text(encoding="utf-8"))
    approved_card_ids = {c.strip() for c in (args.approve_cards or "").split(",") if c.strip()}
    approved_msg_ids: list[str] = []
    for card in cards:
        if card["card_id"] in approved_card_ids:
            approved_msg_ids.extend(card.get("message_ids") or [])
    plan = hr.build_cleanup_plan(res["stage"], res["scan_complete"], res["records"], approved_msg_ids)
    plan_path = out_dir / "cleanup_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已產出清理計畫：{plan_path}（status={plan['status']} | ops={plan['operation_count']} | hash={plan['plan_hash'][:16]}...）")
    return 0


def _append_wal(wal_path: Path, record: dict[str, Any]) -> None:
    with wal_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def cmd_apply(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).expanduser().resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if not hr.verify_plan_hash(plan) or not ms.verify_plan_ready(plan):
        print("錯誤：清理計畫未封口或 Hash 校驗失敗，已中止。", file=sys.stderr)
        return 1
    ops = plan.get("operations") or []
    print(f"計畫校驗通過：{len(ops)} 筆操作（dry_run={args.dry_run}）。")
    if args.dry_run:
        for op in ops[:10]:
            print(f"  [DRY-RUN] {op['message_id']} +{op['add_labels']} -{op['remove_labels']}")
        if len(ops) > 10:
            print(f"  ... 其餘 {len(ops) - 10} 筆略")
        return 0

    host, user, password = load_imap_credentials()
    conn = connect_imap(host, user, password)
    wal_path = plan_path.with_suffix(".wal.jsonl")
    plan_hash = plan["plan_hash"]
    applied = 0
    try:
        for lbl in gs.collect_custom_label_names(ops):
            conn.create(lbl)
        conn.select("INBOX", readonly=False)
        for idx, op in enumerate(ops, start=1):
            uid = op["message_id"].split(":", 1)[-1]
            target_lbl = op["add_labels"][0] if op["add_labels"] else "Zhiyi-ToDelete"
            _append_wal(wal_path, gs.make_wal_record(plan_hash, op["message_id"], [target_lbl], ["INBOX"], "PENDING", ""))
            try:
                st_cp, _ = conn.uid("COPY", uid, target_lbl)
                if st_cp != "OK":
                    raise RuntimeError(f"IMAP COPY failed for UID {uid}")
                # Gmail IMAP: copying to label + removing from INBOX archives it under that label (no EXPUNGE)
                conn.uid("STORE", uid, "+FLAGS.SILENT", "(\\Deleted)")
            except Exception as exc:
                _append_wal(wal_path, gs.make_wal_record(plan_hash, op["message_id"], [target_lbl], ["INBOX"], "FAILED", str(exc)))
                print(f"錯誤：第 {idx}/{len(ops)} 筆失敗：{exc}（已寫入 WAL：{wal_path}）", file=sys.stderr)
                return 1
            _append_wal(wal_path, gs.make_wal_record(plan_hash, op["message_id"], [target_lbl], ["INBOX"], "APPLIED", ""))
            applied += 1
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    print(f"套用完成（{applied} 筆，永不永久刪除）！WAL：{wal_path}")
    return 0


def cmd_undo(args: argparse.Namespace) -> int:
    wal_path = Path(args.wal).expanduser().resolve()
    actions = gs.compute_rollback_actions(wal_path.read_text(encoding="utf-8").splitlines())
    if not actions:
        print("WAL 中無待還原項目。")
        return 0
    host, user, password = load_imap_credentials()
    conn = connect_imap(host, user, password)
    try:
        for act in actions:
            src_lbl = act["remove_labels"][0] if act["remove_labels"] else "Zhiyi-ToDelete"
            uid = act["message_id"].split(":", 1)[-1]
            if conn.select("INBOX", readonly=False)[0] == "OK":
                conn.uid("STORE", uid, "-FLAGS.SILENT", "(\\Deleted)")
            if conn.select(src_lbl, readonly=False)[0] == "OK":
                conn.uid("COPY", uid, "INBOX")
            _append_wal(wal_path, gs.make_wal_record("", act["message_id"], act["add_labels"], act["remove_labels"], "ROLLED_BACK", ""))
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    print(f"WAL 還原完成（{len(actions)} 筆）。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="zhiyimail — 給人與 AI 共用的 Fail-Closed Gmail CLI")
    sub = parser.add_subparsers(dest="mode", required=True)

    p_login = sub.add_parser("login", help="一次登入 IMAP 並安全儲存憑證（之後不再詢問密碼）")
    p_login.add_argument("--user", default="", help="Gmail / IMAP 帳號（含 @gmail.com）")
    p_login.add_argument("--host", default="imap.gmail.com", help="IMAP 伺服器（預設 imap.gmail.com）")

    p_ov = sub.add_parser("overview", help="一鍵唯讀總覽：自動跑完 map + subs + rescue")
    p_ov.add_argument("--query", default="in:inbox", help="搜尋條件")
    p_ov.add_argument("--max-messages", type=int, default=500, help="Big Map 最多掃描封數")
    p_ov.add_argument("--rescue-max", type=int, default=100, help="SPAM/TRASH 各最多掃描封數")
    p_ov.add_argument("--slice-size", type=int, default=100, help="每批拉取封數")
    p_ov.add_argument("--top-n", type=int, default=30, help="Top 寄件網域顯示數量")
    p_ov.add_argument("--core-bin", default=None, help="指定 zhiyimail-core 執行檔路徑")
    p_ov.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="輸出資料夾")

    p_map = sub.add_parser("map", help="Layer 1：唯讀 metadata 斷點續掃畫 Big Map（MAP_ONLY）")
    p_map.add_argument("--query", default="in:inbox", help="搜尋條件（Gmail 支援原生語法）")
    p_map.add_argument("--max-messages", type=int, default=500, help="最多繪製封數")
    p_map.add_argument("--slice-size", type=int, default=100, help="每批拉取與 checkpoint 封數")
    p_map.add_argument("--top-n", type=int, default=30, help="Top 寄件網域顯示數量")
    p_map.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="輸出資料夾")

    p_subs = sub.add_parser("subs", help="從 Big Map 產出訂閱電子報與退訂清單（SUBS.md）")
    p_subs.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="含 map_metadata.jsonl 的資料夾")

    p_res = sub.add_parser("rescue", help="唯讀掃描 SPAM（與可選 TRASH）撈出誤刪重要信並警示釣魚")
    p_res.add_argument("--max-messages", type=int, default=200, help="每個資料夾最多掃描封數")
    p_res.add_argument("--include-trash", action="store_true", help="同時掃描垃圾桶 TRASH")
    p_res.add_argument("--core-bin", default=None, help="指定 zhiyimail-core 執行檔路徑")
    p_res.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="輸出資料夾")

    p_chk = sub.add_parser("check", help="Layer 2：下鑽區塊拉全文跑 Rust 四道硬保護（DECISIONS.md）")
    p_chk.add_argument("query_pos", nargs="?", default=None, help="可選位置參數：下鑽查詢（例如 from:wallstreetzen.com）")
    p_chk.add_argument("--query", default=None, help="下鑽搜尋條件")
    p_chk.add_argument("--max-messages", type=int, default=300, help="最多檢查封數")
    p_chk.add_argument("--max-sent-threads", type=int, default=5000, help="最多收集幾封已寄出信作為回覆保護錨點")
    p_chk.add_argument("--slice-size", type=int, default=50, help="每批拉取封數")
    p_chk.add_argument("--min-age-days", type=int, default=30, help="最低信齡門檻（天）")
    p_chk.add_argument("--scan-complete", action="store_true", default=True, help="標記區塊完整掃描")
    p_chk.add_argument("--core-bin", default=None, help="指定 zhiyimail-core 執行檔路徑")
    p_chk.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="輸出資料夾")

    p_plan = sub.add_parser("plan", help="離線合併 Pass 與人工核准卡片產出 SHA-256 清理計畫")
    p_plan.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="輸出資料夾")
    p_plan.add_argument("--approve-cards", default="", help="逗號分隔核准卡片，如 CARD-01,CARD-02")

    p_apply = sub.add_parser("apply", help="依計畫執行差量貼標籤（預設先 --dry-run，永不永久刪除）")
    p_apply.add_argument("--plan", default=str(ROOT / "out" / "cleanup_plan.json"), help="cleanup_plan.json 路徑")
    p_apply.add_argument("--dry-run", action="store_true", help="僅預覽操作，不實際修改信箱")

    p_undo = sub.add_parser("undo", help="依 JSONL WAL 還原日誌逆向復原標籤")
    p_undo.add_argument("--wal", default=str(ROOT / "out" / "cleanup_plan.wal.jsonl"), help="cleanup_plan.wal.jsonl 路徑")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.mode == "login":
        return cmd_login(args)
    if args.mode == "overview":
        return cmd_overview(args)
    if args.mode == "map":
        return cmd_map(args)
    if args.mode == "subs":
        return cmd_subs(args)
    if args.mode == "rescue":
        return cmd_rescue(args)
    if args.mode == "check":
        args.query = args.query or args.query_pos or "in:inbox older_than:1y"
        return cmd_check(args)
    if args.mode == "plan":
        return cmd_plan(args)
    if args.mode == "apply":
        return cmd_apply(args)
    if args.mode == "undo":
        return cmd_undo(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
