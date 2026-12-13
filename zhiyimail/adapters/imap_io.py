"""Low-level IMAP SSL session, credentials, CAPABILITY & WAL file I/O helpers."""
from __future__ import annotations

from contextlib import contextmanager
import getpass
import imaplib
import json
import os
from pathlib import Path
import re
from typing import Any, Iterator

from zhiyimail.units import imap_protocol as ip
from zhiyimail.units import imap_seam as is_

imaplib._MAXLINE = 10_000_000  # Support 200,000+ message UID SEARCH responses
CREDENTIALS_FILE = Path.home() / ".config" / "zhiyimail" / "credentials.env"


def load_imap_credentials() -> tuple[str, str, str]:
    file_env: dict[str, str] = {}
    for env_file in (Path.cwd() / ".env.local", CREDENTIALS_FILE):
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    file_env[k.strip()] = v.strip().strip('"').strip("'")
    host = os.environ.get("IMAP_HOST") or file_env.get("IMAP_HOST") or "imap.gmail.com"
    user = (
        os.environ.get("GMAIL_USER") or os.environ.get("IMAP_USER")
        or file_env.get("GMAIL_USER") or file_env.get("IMAP_USER")
        or input("Gmail / IMAP account (including @gmail.com): ").strip()
    )
    pw = (
        os.environ.get("GMAIL_APP_PASSWORD") or os.environ.get("IMAP_PASSWORD")
        or file_env.get("GMAIL_APP_PASSWORD") or file_env.get("IMAP_PASSWORD")
        or getpass.getpass("16-char App Password (hidden): ").strip()
    )
    return host, user, pw.replace(" ", "")


def connect_imap(host: str, user: str, password: str) -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL(host, 993)
    conn.login(user, password)
    return conn


@contextmanager
def imap_session(host: str, user: str, password: str) -> Iterator[imaplib.IMAP4_SSL]:
    conn = connect_imap(host, user, password)
    try:
        yield conn
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def detect_provider(conn: imaplib.IMAP4_SSL) -> dict[str, Any]:
    st, data = conn.capability()
    cap_text = " ".join(
        tok.decode("ascii", errors="ignore") for tok in (data or []) if isinstance(tok, bytes)
    ) if st == "OK" else ""
    return ip.detect_imap_capabilities(cap_text)


def select_mailbox_any(
    conn: imaplib.IMAP4_SSL, candidates: list[str], readonly: bool = True, special_flag: str = "",
) -> str | None:
    if special_flag:
        st, lines = conn.list()
        list_lines = [r.decode("ascii", errors="ignore") for r in (lines or []) if isinstance(r, bytes)] if st == "OK" else []
        found = is_.find_special_use_folder(list_lines, special_flag, candidates)
        if found and conn.select(found, readonly=readonly)[0] == "OK":
            return found
    for name in candidates:
        if all(ord(c) < 128 for c in name):
            quoted = f'"{name}"' if (" " in name or "[" in name) else name
            if conn.select(quoted, readonly=readonly)[0] == "OK":
                return name
    return None


def search_uids(conn: imaplib.IMAP4_SSL, query: str, provider_mode: str, today_iso: str) -> list[str]:
    tr = ip.translate_imap_search(query, provider_mode, today_iso)
    if not tr["ok"]:
        raise ValueError(f"Unsupported IMAP search query for {provider_mode}: {tr['error']}")
    status, data = conn.uid("SEARCH", None, *tr["tokens"])
    if status != "OK" or not data or not data[0]:
        return []
    return [tok.decode("ascii") for tok in data[0].split()]


def collect_sent_threads_imap(conn: imaplib.IMAP4_SSL, max_sent: int) -> set[str]:
    if not select_mailbox_any(conn, ["[Gmail]/Sent Mail", "Sent", "Sent Messages"], True, "\\Sent"):
        return set()
    status, data = conn.uid("SEARCH", None, "ALL")
    if status != "OK" or not data or not data[0]:
        return set()
    uids = [tok.decode("ascii") for tok in data[0].split()][-max_sent:]
    thrids: set[str] = set()
    for start in range(0, len(uids), 200):
        st, resp = conn.uid("FETCH", ",".join(uids[start : start + 200]), "(X-GM-THRID)")
        if st != "OK":
            break
        for item in resp:
            if isinstance(item, bytes):
                m = re.search(r"X-GM-THRID\s+(\d+)", item.decode("utf-8", errors="replace"))
                if m:
                    thrids.add(m.group(1))
    return thrids


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_wal(wal_path: Path, record: dict[str, Any]) -> None:
    with wal_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def extract_uidvalidity(conn: imaplib.IMAP4_SSL) -> str:
    _, vals = conn.response("UIDVALIDITY")
    for v in vals or []:
        if isinstance(v, bytes):
            s = v.decode("ascii", errors="ignore").strip()
            if s.isdigit():
                return s
    return ""


def decode_imap_responses(resp: Any) -> list[str]:
    return [
        item.decode("ascii", errors="ignore") if isinstance(item, bytes) else item
        for item in (resp or []) if isinstance(item, (bytes, str))
    ]
