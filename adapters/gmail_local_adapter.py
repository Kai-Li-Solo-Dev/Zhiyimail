#!/usr/bin/env python3
"""Local Gmail API streaming adapter for zhiyimail v1.2.

Thin HTTP/OAuth shell delegating ALL MIME/HTML extraction, reply-thread
anchoring, custom-label collection, and Write-Ahead Log (JSONL) state-machine
logic to the managed unit `py工作/gmail_seam/gmail_seam.py`.

Modes:
  - scan     (default, READ-ONLY via gmail.readonly): streams Gmail messages +
             SENT thread IDs, normalizes via `gmail_seam`, runs compiled Rust
             `zhiyimail-core` + Python `hygiene_rules`, and writes
             decision_cards.json, recommendations.json, scan_result.json, and
             summary.md into --out-dir. Zero mailbox writes.
  - plan     (OFFLINE): merges Pass + human-approved card/message IDs into a
             verified, SHA-256-hashed cleanup_plan.json (zero-Block-overlap).
  - apply    (WRITE via gmail.modify; supports --dry-run): resolves ALL custom
             labels dynamically (e.g. Zhiyi-ToDelete & Zhiyi-SpamTrash), writes
             a per-operation fsync'd JSONL WAL (PENDING -> APPLIED/FAILED), and
             applies delta-only label changes. Never permanently deletes.
  - rollback (WRITE via gmail.modify): computes idempotent reverse operations
             via `gmail_seam.compute_rollback_actions` and restores labels.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py工作" / "gmail_seam"))
sys.path.insert(0, str(ROOT / "py工作" / "hygiene_rules"))
sys.path.insert(0, str(ROOT / "py工作" / "mail_shell"))

import gmail_seam as gs  # noqa: E402
import hygiene_rules as hr  # noqa: E402
import mail_shell as ms  # noqa: E402

SCOPE_READONLY = ["https://www.googleapis.com/auth/gmail.readonly"]
SCOPE_MODIFY = ["https://www.googleapis.com/auth/gmail.modify"]


def resolve_core_binary(explicit_path: str | None) -> str:
    """Locate the compiled zhiyimail-core binary across Windows/macOS/Linux."""
    if explicit_path:
        path = Path(explicit_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"找不到 zhiyimail-core 執行檔：{path}")
        return str(path)
    candidates = [
        ROOT / "target" / "release" / "zhiyimail-core.exe",
        ROOT / "target" / "release" / "zhiyimail-core",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand.resolve())
    raise FileNotFoundError(
        "尚未編譯 zhiyimail-core，請先在專案根目錄執行：cargo build --release"
    )


def build_gmail_service(credentials_path: Path, token_path: Path, scopes: list[str]) -> Any:
    """Authenticate locally with Google OAuth Desktop credentials."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            "請先安裝相依套件：pip install -r requirements-local.txt"
        ) from exc

    creds = None
    if token_path.is_file():
        creds = Credentials.from_authorized_user_file(str(token_path), scopes)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not credentials_path.is_file():
                raise FileNotFoundError(
                    f"找不到 OAuth 憑證檔：{credentials_path}（請依 README.md 下載 Desktop OAuth JSON）"
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
            creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def list_message_ids(service: Any, query: str, max_messages: int, include_spam_trash: bool) -> list[str]:
    """Stream message IDs matching a Gmail search query."""
    ids: list[str] = []
    page_token: str | None = None
    while len(ids) < max_messages:
        batch_size = min(500, max_messages - len(ids))
        resp = (
            service.users()
            .messages()
            .list(
                userId="me",
                q=query,
                maxResults=batch_size,
                pageToken=page_token,
                includeSpamTrash=include_spam_trash,
            )
            .execute()
        )
        for item in resp.get("messages") or []:
            ids.append(item["id"])
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return ids


def list_sent_thread_ids(service: Any, max_sent: int) -> list[str]:
    """Collect thread IDs of SENT messages so in:inbox scans still protect replied threads."""
    thread_ids: set[str] = set()
    fetched = 0
    page_token: str | None = None
    while fetched < max_sent:
        batch_size = min(500, max_sent - fetched)
        resp = (
            service.users()
            .messages()
            .list(userId="me", q="in:sent", maxResults=batch_size, pageToken=page_token)
            .execute()
        )
        items = resp.get("messages") or []
        for item in items:
            tid = item.get("threadId")
            if tid:
                thread_ids.add(tid)
        fetched += len(items)
        page_token = resp.get("nextPageToken")
        if not page_token or not items:
            break
    return sorted(thread_ids)


def fetch_messages_in_slices(
    service: Any,
    message_ids: list[str],
    slice_size: int,
    msg_format: str,
    sent_thread_ids: list[str],
) -> tuple[list[list[dict[str, Any]]], int]:
    """Fetch Gmail messages in chunks and normalize via managed `gmail_seam`."""
    now_utc_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    slices: list[list[dict[str, Any]]] = []
    unreadable = 0
    total = len(message_ids)

    for start in range(0, total, slice_size):
        chunk_ids = message_ids[start : start + slice_size]
        current_slice: list[dict[str, Any]] = []
        for idx, mid in enumerate(chunk_ids, start=start + 1):
            try:
                raw_msg = (
                    service.users()
                    .messages()
                    .get(userId="me", id=mid, format=msg_format)
                    .execute()
                )
                current_slice.append(
                    gs.normalize_gmail_message(raw_msg, now_utc_iso, sent_thread_ids)
                )
            except Exception as exc:
                unreadable += 1
                print(f"[WARN] 無法讀取信件 {mid}：{exc}", file=sys.stderr)
            if idx % 100 == 0 or idx == total:
                print(f"  已讀取 {idx}/{total} 封（不可讀：{unreadable}）...")
        if current_slice:
            slices.append(current_slice)
    return slices, unreadable


def write_summary_markdown(
    out_path: Path,
    query: str,
    res: dict[str, Any],
    cards: list[dict[str, Any]],
    rec: dict[str, Any],
    elapsed_ms: float,
) -> None:
    """Write a human- and Antigravity-friendly Markdown summary of scan results."""
    kinds = Counter(r["kind"] for r in res["records"])
    lines = [
        "# zhiyimail v1.2 本機唯讀掃描摘要",
        "",
        f"- **查詢條件**：`{query}`",
        f"- **掃描總數**：{len(res['records'])} 封（Rust 核心耗時 {elapsed_ms:.1f} ms）",
        f"- **最終判定**：`Block`（硬保護）={kinds.get('Block', 0)} ｜ `Pass`（可清理）={kinds.get('Pass', 0)} ｜ `Undecided`（決策卡片）={kinds.get('Undecided', 0)}",
        f"- **決策卡片總數**：{len(cards)} 張",
        f"- **整域自動封存建議**：{len(rec.get('auto_archive_domain_filters', []))} 個網域",
        f"- **垃圾信救援候選**：{len(rec.get('spam_rescue_candidates', []))} 封",
        "",
        "## 前 30 張決策卡片（依層級與封數排序）",
        "",
        "| 卡片 | 層級 | 分類 | 寄件人 | 封數 | 雙用途警示 | 樣本主旨 |",
        "| :--- | :--- | :--- | :--- | ---: | :---: | :--- |",
    ]
    for card in cards[:30]:
        warn = "是" if card.get("dual_purpose_warning") else ""
        sample = (card.get("sample_subjects") or [""])[0].replace("|", "／")[:60]
        lines.append(
            f"| {card['card_id']} | {card['review_tier']} | {card['category']} | "
            f"`{card['sender']}` | {card['count']} | {warn} | {sample} |"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_scan(args: argparse.Namespace) -> int:
    core_bin = resolve_core_binary(args.core_bin)
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] 連線 Gmail（唯讀 gmail.readonly），查詢：{args.query}")
    service = build_gmail_service(Path(args.credentials), Path(args.token_readonly), SCOPE_READONLY)
    msg_ids = list_message_ids(service, args.query, args.max_messages, args.include_spam)
    print(f"  共找到 {len(msg_ids)} 封信件。")
    if not msg_ids:
        print("查無符合條件的信件。")
        return 0

    print(f"[2/4] 收集 SENT 討論串錨點（最多掃描 {args.max_sent_threads} 封已寄出）...")
    sent_thread_ids = list_sent_thread_ids(service, args.max_sent_threads)
    print(f"  已保護 {len(sent_thread_ids)} 個曾回覆討論串。")

    print(f"[3/4] 分批拉取信件內容（每切片 {args.slice_size} 封，格式：{args.format}）...")
    slices, unreadable = fetch_messages_in_slices(
        service, msg_ids, args.slice_size, args.format, sent_thread_ids
    )

    print("[4/4] 呼叫 zhiyimail-core（Rust）與 hygiene_rules（Python）...")
    payload = ms.build_core_payload(slices, [], args.scan_complete, args.min_age_days)
    payload["unreadable_count"] = unreadable
    t0 = time.perf_counter()
    res = ms.invoke_rust_core(core_bin, payload)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    for rec_item in res.get("records") or []:
        if rec_item.get("year") is None:
            rec_item["year"] = 0

    rec = hr.build_hygiene_recommendations(
        res["stage"], res["scan_complete"], res["records"], res["domain_stats"]
    )
    cards = hr.build_decision_cards(res["records"], res["domain_stats"])

    (out_dir / "scan_result.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "decision_cards.json").write_text(
        json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "recommendations.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_summary_markdown(out_dir / "summary.md", args.query, res, cards, rec, elapsed_ms)

    print(f"完成！已輸出至：{out_dir}")
    print("  - summary.md（給人與 Antigravity 閱讀的總覽）")
    print("  - decision_cards.json（決策卡片清單）")
    print("  - recommendations.json（退訂／網域規則／垃圾信救援建議）")
    print("  - scan_result.json（完整引擎輸出）")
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

    plan = hr.build_cleanup_plan(
        res["stage"], res["scan_complete"], res["records"], approved_msg_ids
    )
    plan_path = out_dir / "cleanup_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已產出清理計畫：{plan_path}")
    print(f"  狀態：{plan['status']} | 預計操作封數：{plan['operation_count']} | Hash：{plan['plan_hash'][:16]}...")
    return 0


def _ensure_label_ids(service: Any, custom_names: list[str]) -> dict[str, str]:
    existing = service.users().labels().list(userId="me").execute().get("labels") or []
    by_name = {lb.get("name"): lb["id"] for lb in existing if lb.get("name") and lb.get("id")}
    resolved: dict[str, str] = {}
    for name in custom_names:
        if name in by_name:
            resolved[name] = by_name[name]
        else:
            created = (
                service.users()
                .labels()
                .create(
                    userId="me",
                    body={
                        "name": name,
                        "labelListVisibility": "labelShow",
                        "messageListVisibility": "show",
                    },
                )
                .execute()
            )
            resolved[name] = created["id"]
    return resolved


def _append_wal_line(wal_path: Path, record: dict[str, Any]) -> None:
    with wal_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def cmd_apply(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).expanduser().resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if not hr.verify_plan_hash(plan) or not ms.verify_plan_ready(plan):
        print("錯誤：清理計畫未封口（STAGED_ONLY）或 Hash 校驗失敗，已中止執行。", file=sys.stderr)
        return 1

    ops = plan.get("operations") or []
    print(f"計畫校驗通過：{len(ops)} 筆操作（dry_run={args.dry_run}）。")
    if args.dry_run:
        for op in ops[:10]:
            print(f"  [DRY-RUN] {op['message_id']} +{op['add_labels']} -{op['remove_labels']}")
        if len(ops) > 10:
            print(f"  ... 其餘 {len(ops) - 10} 筆略")
        return 0

    service = build_gmail_service(Path(args.credentials), Path(args.token_modify), SCOPE_MODIFY)
    custom_names = gs.collect_custom_label_names(ops)
    label_map = _ensure_label_ids(service, custom_names)
    wal_path = plan_path.with_suffix(".wal.jsonl")
    plan_hash = plan["plan_hash"]

    applied = 0
    for idx, op in enumerate(ops, start=1):
        add_ids = [label_map.get(lb, lb) for lb in op["add_labels"]]
        rem_ids = [label_map.get(lb, lb) for lb in op["remove_labels"]]
        _append_wal_line(
            wal_path, gs.make_wal_record(plan_hash, op["message_id"], add_ids, rem_ids, "PENDING", "")
        )
        try:
            service.users().messages().modify(
                userId="me",
                id=op["message_id"],
                body={"addLabelIds": add_ids, "removeLabelIds": rem_ids},
            ).execute()
        except Exception as exc:
            _append_wal_line(
                wal_path,
                gs.make_wal_record(plan_hash, op["message_id"], add_ids, rem_ids, "FAILED", str(exc)),
            )
            print(
                f"錯誤：第 {idx}/{len(ops)} 筆（{op['message_id']}）套用失敗：{exc}\n"
                f"已成功套用 {applied} 筆，WAL 已即時落盤至 {wal_path}，可隨時執行 rollback 還原。",
                file=sys.stderr,
            )
            return 1
        _append_wal_line(
            wal_path, gs.make_wal_record(plan_hash, op["message_id"], add_ids, rem_ids, "APPLIED", "")
        )
        applied += 1
        if idx % 50 == 0 or idx == len(ops):
            print(f"  已套用 {idx}/{len(ops)} 筆...")

    print(f"套用完成！已寫入逐筆還原日誌：{wal_path}")
    return 0


def cmd_rollback(args: argparse.Namespace) -> int:
    wal_path = Path(args.wal).expanduser().resolve()
    wal_lines = wal_path.read_text(encoding="utf-8").splitlines()
    actions = gs.compute_rollback_actions(wal_lines)
    if not actions:
        print("WAL 中無待還原項目。")
        return 0

    service = build_gmail_service(Path(args.credentials), Path(args.token_modify), SCOPE_MODIFY)
    for idx, act in enumerate(actions, start=1):
        service.users().messages().modify(
            userId="me",
            id=act["message_id"],
            body={"addLabelIds": act["add_labels"], "removeLabelIds": act["remove_labels"]},
        ).execute()
        _append_wal_line(
            wal_path,
            gs.make_wal_record("", act["message_id"], act["add_labels"], act["remove_labels"], "ROLLED_BACK", ""),
        )
        if idx % 50 == 0 or idx == len(actions):
            print(f"  已還原 {idx}/{len(actions)} 筆...")
    print("WAL 差量還原完成，原本保留的使用者自訂標籤不受影響。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="zhiyimail v1.2 本機 Gmail API 轉接器")
    parser.add_argument("--credentials", default="credentials.json", help="Google OAuth Desktop 憑證路徑")
    parser.add_argument("--token-readonly", default="token_readonly.json", help="唯讀 Token 快取路徑")
    parser.add_argument("--token-modify", default="token_modify.json", help="寫入 Token 快取路徑")
    sub = parser.add_subparsers(dest="mode", required=True)

    p_scan = sub.add_parser("scan", help="唯讀掃描 Gmail 並產出決策卡片（零寫入）")
    p_scan.add_argument("--query", default="in:inbox older_than:1y", help="Gmail 搜尋語法")
    p_scan.add_argument("--max-messages", type=int, default=500, help="最多掃描封數")
    p_scan.add_argument("--max-sent-threads", type=int, default=5000, help="最多收集幾封已寄出信作為回覆討論串保護錨點")
    p_scan.add_argument("--slice-size", type=int, default=200, help="每切片封數")
    p_scan.add_argument("--min-age-days", type=int, default=30, help="最低信齡門檻（天）")
    p_scan.add_argument("--format", choices=["full", "metadata"], default="full", help="Gmail 抓取格式")
    p_scan.add_argument("--include-spam", action="store_true", help="是否一併掃描垃圾信匣")
    p_scan.add_argument("--scan-complete", action="store_true", help="標記為完整掃描以允許後續封口計畫")
    p_scan.add_argument("--core-bin", default=None, help="指定 zhiyimail-core 執行檔路徑")
    p_scan.add_argument("--out-dir", default="out", help="輸出資料夾")

    p_plan = sub.add_parser("plan", help="離線合併 Pass 與人工核准卡片產出清理計畫")
    p_plan.add_argument("--out-dir", default="out", help="包含 scan_result.json 與 decision_cards.json 的資料夾")
    p_plan.add_argument("--approve-cards", default="", help="逗號分隔的核准卡片代碼，例如 CARD-01,CARD-02")

    p_apply = sub.add_parser("apply", help="依計畫執行差量貼標籤（支援多自訂標籤與逐筆 JSONL WAL，不永久刪除）")
    p_apply.add_argument("--plan", required=True, help="cleanup_plan.json 路徑")
    p_apply.add_argument("--dry-run", action="store_true", help="僅預覽操作，不實際呼叫 Gmail API")

    p_rb = sub.add_parser("rollback", help="依 JSONL WAL 還原日誌逆向冪等復原標籤")
    p_rb.add_argument("--wal", required=True, help="cleanup_plan.wal.jsonl 路徑")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.mode == "scan":
        return cmd_scan(args)
    if args.mode == "plan":
        return cmd_plan(args)
    if args.mode == "apply":
        return cmd_apply(args)
    if args.mode == "rollback":
        return cmd_rollback(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
