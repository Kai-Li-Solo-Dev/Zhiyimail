#!/usr/bin/env python3
"""Zero-dependency IMAP CLI thin I/O shell for zhiyimail v0.1.1.

Delegates all pure logic to managed Zhiyi units under `zhiyimail.units`:
  - big_map       : Layer 1 MAP_ONLY resumable Big Map, SUBS & RESCUE reports
  - imap_seam     : RFC 2047/822 parsing, IMAP metadata & RFC 6154 discovery
  - imap_protocol : CAPABILITY routing, X-GM-MSGID/COPYUID, SEARCH translation & WAL refs
  - gmail_seam    : Authoritative JSONL WAL state machine
  - hygiene_rules : Decision Cards, recommendations, SHA-256 cleanup plan
  - mail_shell    : Compiled Rust `zhiyimail-core` invocation & plan verification
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import getpass
import imaplib
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Iterator

from zhiyimail.adapters.core_locator import default_out_dir, resolve_core_binary
from zhiyimail.units import big_map as bm
from zhiyimail.units import gmail_seam as gs
from zhiyimail.units import hygiene_rules as hr
from zhiyimail.units import imap_protocol as ip
from zhiyimail.units import imap_seam as is_
from zhiyimail.units import mail_shell as ms

imaplib._MAXLINE = 10_000_000  # Support 200,000+ message UID SEARCH responses

HEADER_FETCH_FIELDS = (
    "FROM SUBJECT DATE LIST-UNSUBSCRIBE AUTHENTICATION-RESULTS "
    "PRECEDENCE AUTO-SUBMITTED LIST-ID"
)

from zhiyimail.adapters.imap_io import (  # noqa: E402
    CREDENTIALS_FILE,
    append_wal as _append_wal,
    collect_sent_threads_imap as _collect_sent_threads_imap,
    connect_imap,
    decode_imap_responses as _decode_imap_responses,
    detect_provider as _detect_provider,
    extract_uidvalidity as _extract_uidvalidity,
    imap_session as _imap_session,
    load_imap_credentials,
    read_jsonl as _read_jsonl,
    search_uids as _search_uids,
    select_mailbox_any as _select_mailbox_any,
)


def _parse_imap_meta_line(meta_bytes: bytes) -> tuple[str, str, list[str], bool, str]:
    text = meta_bytes.decode("utf-8", errors="replace")
    parsed = is_.parse_imap_meta_line(text)
    return parsed["uid"], parsed["thread_id"], parsed["labels"], parsed["is_starred"], ip.extract_gm_msgid(text)


def _rfc822_to_core_email(
    uid: str, thrid: str, labels: list[str], is_starred: bool,
    raw_bytes: bytes, now_utc: datetime, sent_threads: set[str],
    in_spam: bool = False, gm_msgid: str = "",
) -> dict[str, Any]:
    rec = is_.parse_rfc822_text_to_core(
        uid, thrid, labels, is_starred, raw_bytes.decode("latin-1"),
        now_utc.isoformat(), sorted(sent_threads), in_spam or ("SPAM" in labels),
    )
    rec["parse_error"] = bool(rec.get("parse_error"))
    if gm_msgid:
        rec["gm_msgid"] = gm_msgid
    return rec


def cmd_login(args: argparse.Namespace) -> int:
    host = (args.host or "imap.gmail.com").strip()
    user = (args.user or "").strip() or input("Gmail / IMAP account (including @gmail.com): ").strip()
    password = getpass.getpass("16-char App Password (hidden): ").strip().replace(" ", "")
    print(f"Verifying {user} @ {host} ...")
    try:
        with _imap_session(host, user, password) as conn:
            conn.select("INBOX", readonly=True)
    except Exception as exc:
        print(f"Login failed: {exc}", file=sys.stderr)
        return 1
    CREDENTIALS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CREDENTIALS_FILE.write_text(
        f"IMAP_HOST={host}\nGMAIL_USER={user}\nGMAIL_APP_PASSWORD={password}\n", encoding="utf-8",
    )
    os.chmod(CREDENTIALS_FILE, 0o600)
    print(f"Login succeeded! Credentials saved to {CREDENTIALS_FILE} (chmod 600).")
    return 0


def cmd_map(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    slices_file, ckpt_file = out_dir / "map_metadata.jsonl", out_dir / "map_checkpoint.json"
    host, user, password = load_imap_credentials()
    now_utc = datetime.now(timezone.utc)
    today_iso = now_utc.date().isoformat()
    print(f"[1/2] Connecting to IMAP ({host}, read-only), Big Map query: {args.query}")
    with _imap_session(host, user, password) as conn:
        caps = _detect_provider(conn)
        pmode = caps["provider_mode"]
        conn.select("INBOX", readonly=True)
        all_uids = list(reversed(_search_uids(conn, args.query, pmode, today_iso)))[: args.max_messages]
        done_ids = json.loads(ckpt_file.read_text(encoding="utf-8")).get("done_ids", []) if ckpt_file.is_file() else []
        pending = bm.compute_pending_ids(all_uids, done_ids)
        print(f"  Provider={pmode} | Total {len(all_uids)} messages ({len(done_ids)} cached, {len(pending)} pending)...")
        done_set = set(done_ids)
        spec = (
            f"(UID FLAGS X-GM-MSGID X-GM-THRID X-GM-LABELS BODY.PEEK[HEADER.FIELDS ({HEADER_FETCH_FIELDS})])"
            if caps["has_gm_ext"] else f"(UID FLAGS BODY.PEEK[HEADER.FIELDS ({HEADER_FETCH_FIELDS})])"
        )
        with slices_file.open("a", encoding="utf-8") as fh:
            for start in range(0, len(pending), args.slice_size):
                st, resp = conn.uid("FETCH", ",".join(pending[start : start + args.slice_size]), spec)
                if st != "OK":
                    print("[WARN] IMAP FETCH interrupted (checkpoint saved; re-run to resume)", file=sys.stderr)
                    break
                for item in resp:
                    if not isinstance(item, tuple) or len(item) < 2:
                        continue
                    uid, thrid, labels, is_starred, gm_msgid = _parse_imap_meta_line(item[0])
                    if not uid:
                        continue
                    norm = _rfc822_to_core_email(uid, thrid, labels or ["INBOX"], is_starred, item[1], now_utc, set(), gm_msgid=gm_msgid)
                    fh.write(json.dumps(bm.classify_metadata_row(norm, now_utc.year), ensure_ascii=False) + "\n")
                    done_set.add(uid)
                fh.flush()
                ckpt_file.write_text(json.dumps({"done_ids": sorted(done_set), "total": len(all_uids)}, ensure_ascii=False), encoding="utf-8")
                print(f"  Big Map progress: {len(done_set)}/{len(all_uids)} messages...")
    summary = bm.build_big_map_summary(_read_jsonl(slices_file), len(all_uids), args.top_n)
    (out_dir / "big_map.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "BIG_MAP.md").write_text(bm.render_big_map_markdown(summary), encoding="utf-8")
    print(f"[2/2] Big Map complete (MAP_ONLY, zero deletions): {out_dir / 'BIG_MAP.md'}")
    return 0


def cmd_subs(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).expanduser().resolve()
    slices_file = out_dir / "map_metadata.jsonl"
    if not slices_file.is_file():
        print(f"Error: {slices_file} not found. Run `zhiyimail map` first.", file=sys.stderr)
        return 1
    subs = bm.build_subscriptions_summary(_read_jsonl(slices_file))
    (out_dir / "subs.json").write_text(json.dumps(subs, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "SUBS.md").write_text(bm.render_subscriptions_markdown(subs), encoding="utf-8")
    print(f"Subscriptions report written ({len(subs)} senders): {out_dir / 'SUBS.md'}")
    return 0


def cmd_rescue(args: argparse.Namespace) -> int:
    core_bin = resolve_core_binary(args.core_bin)
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    host, user, password = load_imap_credentials()
    now_utc = datetime.now(timezone.utc)
    print(f"[1/2] Connecting to IMAP ({host}, read-only), scanning SPAM{' + TRASH' if args.include_trash else ''}...")
    core_emails: list[dict[str, Any]] = []
    origin_folders: dict[str, str] = {}
    seen_ids: set[str] = set()
    folders = [("SPAM", "\\Junk", ["[Gmail]/Spam", "Junk", "Spam"])]
    if args.include_trash:
        folders.append(("TRASH", "\\Trash", ["[Gmail]/Trash", "Trash"]))
    with _imap_session(host, user, password) as conn:
        caps = _detect_provider(conn)
        spec = "(UID FLAGS X-GM-MSGID X-GM-THRID X-GM-LABELS BODY.PEEK[])" if caps["has_gm_ext"] else "(UID FLAGS BODY.PEEK[])"
        for origin_tag, sp_flag, candidates in folders:
            picked = _select_mailbox_any(conn, candidates, True, sp_flag)
            if not picked:
                continue
            st, data = conn.uid("SEARCH", None, "ALL")
            if st != "OK" or not data or not data[0]:
                continue
            uids = list(reversed([tok.decode("ascii") for tok in data[0].split()]))[: args.max_messages]
            print(f"  Scanning {picked} ({len(uids)} messages)...")
            for start in range(0, len(uids), 50):
                fst, resp = conn.uid("FETCH", ",".join(uids[start : start + 50]), spec)
                if fst != "OK":
                    continue
                for item in resp:
                    if not isinstance(item, tuple) or len(item) < 2:
                        continue
                    uid, thrid, labels, is_starred, gm_msgid = _parse_imap_meta_line(item[0])
                    mid = f"{origin_tag.lower()}:{uid}"
                    if not uid or mid in seen_ids:
                        continue
                    seen_ids.add(mid)
                    rec = _rfc822_to_core_email(uid, thrid, labels, is_starred, item[1], now_utc, set(), in_spam=True, gm_msgid=gm_msgid)
                    rec["message_id"] = mid
                    origin_folders[mid] = origin_tag
                    core_emails.append(rec)
    if not core_emails:
        (out_dir / "RESCUE.md").write_text(bm.render_rescue_markdown([], {}), encoding="utf-8")
        print(f"[2/2] No messages found in SPAM/TRASH: {out_dir / 'RESCUE.md'}")
        return 0
    res = ms.invoke_rust_core(core_bin, ms.build_core_payload([core_emails], [], True, 30))
    (out_dir / "rescue_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "RESCUE.md").write_text(bm.render_rescue_markdown(res["records"], origin_folders), encoding="utf-8")
    print(f"[2/2] Rescue report written: {out_dir / 'RESCUE.md'}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    core_bin = resolve_core_binary(args.core_bin)
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    host, user, password = load_imap_credentials()
    now_utc = datetime.now(timezone.utc)
    today_iso = now_utc.date().isoformat()
    print(f"[1/4] Connecting to IMAP ({host}, read-only), drill-down query: {args.query}")
    slices: list[list[dict[str, Any]]] = []
    gm_msgids: dict[str, str] = {}
    with _imap_session(host, user, password) as conn:
        caps = _detect_provider(conn)
        pmode = caps["provider_mode"]
        sent_threads = _collect_sent_threads_imap(conn, args.max_sent_threads) if caps["has_gm_ext"] else set()
        print(f"[2/4] Provider={pmode} | Protected {len(sent_threads)} replied thread anchor(s) from SENT.")
        conn.select("INBOX", readonly=True)
        uids = list(reversed(_search_uids(conn, args.query, pmode, today_iso)))[: args.max_messages]
        print(f"[3/4] Found {len(uids)} message(s); fetching full bodies (BODY.PEEK[])...")
        if not uids:
            print("No matching messages found.")
            return 0
        spec = "(UID FLAGS X-GM-MSGID X-GM-THRID X-GM-LABELS BODY.PEEK[])" if caps["has_gm_ext"] else "(UID FLAGS BODY.PEEK[])"
        for start in range(0, len(uids), args.slice_size):
            st, resp = conn.uid("FETCH", ",".join(uids[start : start + args.slice_size]), spec)
            if st != "OK":
                continue
            cur = []
            for item in resp:
                if not isinstance(item, tuple) or len(item) < 2:
                    continue
                uid, thrid, labels, is_starred, gm_msgid = _parse_imap_meta_line(item[0])
                if not uid:
                    continue
                rec = _rfc822_to_core_email(uid, thrid, labels or ["INBOX"], is_starred, item[1], now_utc, sent_threads, gm_msgid=gm_msgid)
                if gm_msgid:
                    gm_msgids[rec["message_id"]] = gm_msgid
                cur.append(rec)
            if cur:
                slices.append(cur)
            print(f"  Fetched {min(start + args.slice_size, len(uids))}/{len(uids)} messages...")
    print("[4/4] Running zhiyimail-core (Rust) and hygiene_rules (Python)...")
    t0 = time.perf_counter()
    res = ms.invoke_rust_core(core_bin, ms.build_core_payload(slices, [], args.scan_complete, args.min_age_days))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    for r in res.get("records") or []:
        if r.get("year") is None:
            r["year"] = 0
        if r.get("message_id") in gm_msgids:
            r["gm_msgid"] = gm_msgids[r["message_id"]]
    dom_ok = bm.is_domain_scope_complete(args.query, bool(res["scan_complete"]))
    rec = hr.build_hygiene_recommendations(res["stage"], dom_ok, res["records"], res["domain_stats"])
    cards = hr.build_decision_cards(res["records"], res["domain_stats"])
    for fname, obj in (("scan_result.json", res), ("decision_cards.json", cards), ("recommendations.json", rec)):
        (out_dir / fname).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    kinds = Counter(r["kind"] for r in res["records"])
    lines = [
        "# Zhiyimail Drill-Down Decision Cards (DECISIONS.md)", "",
        f"- **Query**: `{args.query}` (domain scope complete: `{dom_ok}`)",
        f"- **Scanned**: {len(res['records'])} messages (Rust core: {elapsed_ms:.1f} ms)",
        f"- **Verdicts**: `Block`={kinds.get('Block', 0)} | `Pass`={kinds.get('Pass', 0)} | `Undecided`={kinds.get('Undecided', 0)}",
        f"- **Decision Cards**: {len(cards)}", "",
        "| Card | Tier | Category | Sender | Count | Dual-Purpose | Sample Subjects |",
        "| :--- | :--- | :--- | :--- | ---: | :---: | :--- |",
    ]
    for c in cards[:30]:
        warn = "⚠️" if c.get("dual_purpose_warning") else ""
        samples = " / ".join(s.replace("|", "/")[:40] for s in (c.get("sample_subjects") or [""])[:3])
        lines.append(f"| {c['card_id']} | {c['review_tier']} | {c['category']} | `{c['sender']}` | {c['count']} | {warn} | {samples} |")
    (out_dir / "DECISIONS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Done! Written: {out_dir / 'DECISIONS.md'}")
    return 0


def cmd_overview(args: argparse.Namespace) -> int:
    for fn, ns in (
        (cmd_map, argparse.Namespace(query=args.query, max_messages=args.max_messages, slice_size=args.slice_size, top_n=args.top_n, out_dir=args.out_dir)),
        (cmd_subs, argparse.Namespace(out_dir=args.out_dir)),
        (cmd_rescue, argparse.Namespace(max_messages=args.rescue_max, include_trash=True, core_bin=args.core_bin, out_dir=args.out_dir)),
    ):
        rc = fn(ns)
        if rc != 0:
            return rc
    out_dir = Path(args.out_dir).expanduser().resolve()
    print(f"\n=== Overview complete (read-only) ===\n  1. {out_dir / 'BIG_MAP.md'}\n  2. {out_dir / 'SUBS.md'}\n  3. {out_dir / 'RESCUE.md'}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).expanduser().resolve()
    res = json.loads((out_dir / "scan_result.json").read_text(encoding="utf-8"))
    cards = json.loads((out_dir / "decision_cards.json").read_text(encoding="utf-8"))
    approved = {c.strip() for c in (args.approve_cards or "").split(",") if c.strip()}
    msg_ids = [mid for card in cards if card["card_id"] in approved for mid in (card.get("message_ids") or [])]
    plan = hr.build_cleanup_plan(res["stage"], res["scan_complete"], res["records"], msg_ids)
    gm_map = {r["message_id"]: r["gm_msgid"] for r in res.get("records") or [] if r.get("gm_msgid")}
    if gm_map:
        plan["gm_msgids"] = {op["message_id"]: gm_map[op["message_id"]] for op in plan.get("operations") or [] if op["message_id"] in gm_map}
    plan_path = out_dir / "cleanup_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Cleanup plan written: {plan_path} (status={plan['status']} | ops={plan['operation_count']} | hash={plan['plan_hash'][:16]}...)")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).expanduser().resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if not hr.verify_plan_hash(plan) or not ms.verify_plan_ready(plan):
        print("Error: cleanup plan is not READY or failed SHA-256 verification. Aborted.", file=sys.stderr)
        return 1
    ops = plan.get("operations") or []
    gm_map = plan.get("gm_msgids") or {}
    print(f"Plan verified: {len(ops)} operation(s) (dry_run={args.dry_run}).")
    if args.dry_run:
        for op in ops[:10]:
            print(f"  [DRY-RUN] {op['message_id']} +{op['add_labels']} -{op['remove_labels']}")
        return 0
    host, user, password = load_imap_credentials()
    wal_path, plan_hash, applied = plan_path.with_suffix(".wal.jsonl"), plan["plan_hash"], 0
    with _imap_session(host, user, password) as conn:
        caps = _detect_provider(conn)
        pmode = caps["provider_mode"]
        guard = ip.plan_imap_apply_guard(pmode)
        if not guard["allowed"]:
            print(f"Error: server capability check failed ({guard['reason']}). Aborted.", file=sys.stderr)
            return 1
        for lbl in gs.collect_custom_label_names(ops):
            conn.create(lbl)
        conn.select("INBOX", readonly=False)
        for idx, op in enumerate(ops, start=1):
            uid = op["message_id"].split(":", 1)[-1]
            target_lbl = op["add_labels"][0] if op["add_labels"] else "Zhiyi-ToDelete"
            _append_wal(wal_path, gs.make_wal_record(plan_hash, op["message_id"], [target_lbl], ["INBOX"], "PENDING", ""))
            try:
                st, cresp = conn.uid("COPY", uid, target_lbl)
                if st != "OK":
                    raise RuntimeError(f"IMAP COPY failed for UID {uid}")
                copyuid = ip.parse_copyuid_response(_decode_imap_responses(cresp))
                wal_ref = ip.build_imap_wal_ref(pmode, uid, str(gm_map.get(op["message_id"], "")), copyuid)
                if not wal_ref:
                    raise RuntimeError(f"Fail-closed: missing reversible WAL anchor for {op['message_id']} ({pmode})")
                conn.uid("STORE", uid, "+FLAGS.SILENT", "(\\Deleted)")
            except Exception as exc:
                _append_wal(wal_path, gs.make_wal_record(plan_hash, op["message_id"], [target_lbl], ["INBOX"], "FAILED", str(exc)))
                print(f"Error on op {idx}/{len(ops)}: {exc} (WAL: {wal_path})", file=sys.stderr)
                return 1
            rec = gs.make_wal_record(plan_hash, op["message_id"], [target_lbl], ["INBOX"], "APPLIED", "")
            rec["wal_ref"] = wal_ref
            _append_wal(wal_path, rec)
            applied += 1
    print(f"Applied {applied} operation(s) (no permanent deletion). WAL: {wal_path}")
    return 0


def cmd_undo(args: argparse.Namespace) -> int:
    wal_path = Path(args.wal).expanduser().resolve()
    raw_lines = wal_path.read_text(encoding="utf-8").splitlines()
    actions = gs.compute_rollback_actions(raw_lines)
    if not actions:
        print("No pending rollback actions in WAL.")
        return 0
    ref_map: dict[str, str] = {}
    for ln in raw_lines:
        if ln.strip():
            obj = json.loads(ln)
            if obj.get("wal_ref"):
                ref_map[str(obj.get("message_id", ""))] = str(obj["wal_ref"])
    host, user, password = load_imap_credentials()
    restored = 0
    with _imap_session(host, user, password) as conn:
        for act in actions:
            src_lbl = act["remove_labels"][0] if act["remove_labels"] else "Zhiyi-ToDelete"
            parsed = ip.parse_imap_wal_ref(ref_map.get(act["message_id"], ""))
            if parsed["kind"] == "invalid":
                print(f"Error: missing/invalid WAL anchor for {act['message_id']}; refusing blind UID rollback.", file=sys.stderr)
                return 1
            if conn.select(src_lbl, readonly=False)[0] != "OK":
                print(f"Error: cannot select folder {src_lbl} for rollback.", file=sys.stderr)
                return 1
            if parsed["kind"] == "gmail_msgid":
                st, data = conn.uid("SEARCH", None, "X-GM-MSGID", parsed["gm_msgid"])
                dst_uids = [t.decode("ascii") for t in data[0].split()] if (st == "OK" and data and data[0]) else []
                if not dst_uids:
                    print(f"Error: X-GM-MSGID {parsed['gm_msgid']} not found in {src_lbl}.", file=sys.stderr)
                    return 1
                target_uid = dst_uids[0]
            else:
                if _extract_uidvalidity(conn) != parsed["uidvalidity"]:
                    print(f"Error: UIDVALIDITY mismatch on {src_lbl} (expected {parsed['uidvalidity']}). Aborted.", file=sys.stderr)
                    return 1
                target_uid = parsed["dst_uid"]
            if conn.uid("COPY", target_uid, "INBOX")[0] != "OK":
                print(f"Error: failed to COPY UID {target_uid} back to INBOX.", file=sys.stderr)
                return 1
            conn.uid("STORE", target_uid, "+FLAGS.SILENT", "(\\Deleted)")
            _append_wal(wal_path, gs.make_wal_record("", act["message_id"], act["add_labels"], act["remove_labels"], "ROLLED_BACK", ""))
            restored += 1
    print(f"WAL rollback complete ({restored} message(s) restored).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    out_default = default_out_dir()
    parser = argparse.ArgumentParser(description="zhiyimail — Fail-Closed Local Gmail/IMAP Guardrail CLI")
    sub = parser.add_subparsers(dest="mode", required=True)
    specs = {
        "login": ("Authenticate IMAP once and save chmod-600 credentials", [("--user", {"default": ""}), ("--host", {"default": "imap.gmail.com"})]),
        "overview": ("One-command read-only overview: map + subs + rescue", [("--query", {"default": "in:inbox"}), ("--max-messages", {"type": int, "default": 500}), ("--rescue-max", {"type": int, "default": 100}), ("--slice-size", {"type": int, "default": 100}), ("--top-n", {"type": int, "default": 30}), ("--core-bin", {"default": None}), ("--out-dir", {"default": out_default})]),
        "map": ("Layer 1: read-only resumable header Big Map (MAP_ONLY)", [("--query", {"default": "in:inbox"}), ("--max-messages", {"type": int, "default": 500}), ("--slice-size", {"type": int, "default": 100}), ("--top-n", {"type": int, "default": 30}), ("--out-dir", {"default": out_default})]),
        "subs": ("Build deduplicated subscriptions report (SUBS.md)", [("--out-dir", {"default": out_default})]),
        "rescue": ("Scan SPAM (+ optional TRASH) for false-positive important mail", [("--max-messages", {"type": int, "default": 200}), ("--include-trash", {"action": "store_true"}), ("--core-bin", {"default": None}), ("--out-dir", {"default": out_default})]),
        "check": ("Layer 2: full-body drill-down through Rust 4-gate core", [("query_pos", {"nargs": "?", "default": None}), ("--query", {"default": None}), ("--max-messages", {"type": int, "default": 300}), ("--max-sent-threads", {"type": int, "default": 5000}), ("--slice-size", {"type": int, "default": 50}), ("--min-age-days", {"type": int, "default": 30}), ("--scan-complete", {"action": "store_true", "default": True}), ("--core-bin", {"default": None}), ("--out-dir", {"default": out_default})]),
        "plan": ("Build SHA-256 cleanup plan (Pass + approved cards, 0 Block overlap)", [("--out-dir", {"default": out_default}), ("--approve-cards", {"default": ""})]),
        "apply": ("Apply delta labels from plan (never permanently deletes)", [("--plan", {"default": str(Path(out_default) / "cleanup_plan.json")}), ("--dry-run", {"action": "store_true"})]),
        "undo": ("Roll back applied labels in reverse order from JSONL WAL", [("--wal", {"default": str(Path(out_default) / "cleanup_plan.wal.jsonl")})]),
    }
    for name, (help_txt, arg_defs) in specs.items():
        p = sub.add_parser(name, help=help_txt)
        for flag, kw in arg_defs:
            p.add_argument(flag, **kw)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.mode == "check":
        args.query = args.query or args.query_pos or "in:inbox older_than:1y"
    dispatch = {
        "login": cmd_login, "overview": cmd_overview, "map": cmd_map, "subs": cmd_subs,
        "rescue": cmd_rescue, "check": cmd_check, "plan": cmd_plan, "apply": cmd_apply, "undo": cmd_undo,
    }
    return dispatch[args.mode](args)


if __name__ == "__main__":
    raise SystemExit(main())
