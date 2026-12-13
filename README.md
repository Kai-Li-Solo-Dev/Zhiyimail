# Zhiyimail

> Zhiyi (執藝) — from Zuo Zhuan (《左傳·襄公十四年》): 「工執藝事以諫」
> "Craftspeople hold fast to their craft to keep things in check."

English | [繁體中文](README.zh-TW.md)

**Fail-Closed Local Email Guardrail for Humans & AI Agents** — a zero-cloud, deterministic Rust + Python engine built to map, rescue, and safely clean massive Gmail/IMAP mailboxes (10,000–200,000+ emails) without risking false deletions or burning AI context tokens.

![How Zhiyimail Protects Your Inbox](docs/images/how-it-works.jpg)

## Why Zhiyimail?

Giving an AI agent direct access to your mailbox has three failure modes: massive HTML bodies blow up context windows, prompt injections or LLM guesses can delete critical emails, and permanent deletes cannot be undone. `Zhiyimail` solves all three:

- **Zero-LLM Rust Hard-Protection Core (`zhiyimail-core`, pure `std`)** — 4 deterministic safety gates protect 2FA recovery codes, bank charges, invoices, `.gov` / `.gov.tw` domains, legal contracts, starred items, and threads you replied to (`SENT` anchors).
- **99% Token Compression (Two-Layer Architecture)** — Layer 1 (`map`) reads headers only (`MAP_ONLY`, resumable on 429) to produce a 1-page `BIG_MAP.md` and deduplicated `SUBS.md`; Layer 2 (`check`) fetches full bodies only for the slice you and your AI select.
- **Zero-Block-Overlap & Reversible WAL** — Never calls permanent delete (`EXPUNGE` / `messages.delete`). `apply` only adds a `Zhiyi-ToDelete` label and archives out of `INBOX`, writing a per-message `fsync` JSONL Write-Ahead Log so `zhiyimail undo` restores your exact original labels.
- **30-Second Setup (No Google Cloud OAuth Needed)** — Uses standard IMAP + a 16-character Gmail App Password (works with Gmail, iCloud, Yahoo, Fastmail, etc., zero Python dependencies).

## 30-Second Setup

![30-Second Setup Guide](docs/images/how-to-setup.jpg)

### Step 1: Install
```bash
# Install the Rust hard-protection core
cargo install zhiyimail-core

# Install the Python CLI
pip install zhiyimail
```
*(Or build from source: `cargo build --release` and symlink `adapters/imap_local_adapter.py` to `~/.local/bin/zhiyimail`.)*

### Step 2: Get a 16-Character Gmail App Password (No Google Cloud Console)
1. Make sure **2-Step Verification** is enabled on your Google Account.
2. In Gmail web: **Settings (gear) → See all settings → Forwarding and POP/IMAP → Enable IMAP → Save Changes**.
3. Open **https://myaccount.google.com/apppasswords**, enter `zhiyimail`, and click **Create**.
4. Copy the **16-character password** (you can revoke it anytime on the same page).

### Step 3: Log In Once
```bash
zhiyimail login
```
Enter your full Gmail address (including `@gmail.com`) and the 16-character App Password. Credentials are verified live and saved locally with `chmod 600` to `~/.config/zhiyimail/credentials.env` (never committed to Git).

---

## Use with Your AI Agent (Recommended)

Copy [SKILL.md](SKILL.md) into your AI agent's skills directory (e.g., `~/.gemini/config/skills/zhiyimail/SKILL.md` for Antigravity, or Claude Code / OpenClaw). Then just talk naturally:

- *"Analyze my inbox and show me who is sending the most clutter."*
- *"Check my Spam folder for anything important I shouldn't miss."*
- *"List my newsletter subscriptions so I can see what to unsubscribe from."*
- *"Safely clean my old GitHub PR notifications and promo ads."*

Your AI will always run read-only overview/checks first, show you `DECISIONS.md` cards, and only label approved items after `--dry-run`.

---

## Manual Quick Start (5 Simple Verbs)

```bash
# 1. One-command read-only overview (runs map + subs + rescue, zero writes)
zhiyimail overview --max-messages 500 --rescue-max 100

# 2. Drill down into a specific slice from BIG_MAP.md (full-body Rust 4-gate scan)
zhiyimail check "from:github.com" --max-messages 200 --min-age-days 0 --out-dir out_slice

# 3. Build a SHA-256 signed cleanup plan (Pass + human-approved cards, strictly 0 Block overlap)
zhiyimail plan --out-dir out_slice --approve-cards "CARD-01"

# 4. Dry-run first, then apply delta labels (never permanently deletes)
zhiyimail apply --plan out_slice/cleanup_plan.json --dry-run
zhiyimail apply --plan out_slice/cleanup_plan.json

# 5. Undo anytime from the JSONL Write-Ahead Log
zhiyimail undo --wal out_slice/cleanup_plan.wal.jsonl
```

## Optional: Google Cloud OAuth Gmail API Adapter

If you prefer Gmail REST API OAuth over IMAP App Passwords, see `adapters/gmail_local_adapter.py`:
```bash
pip install "zhiyimail[gmail-oauth]"
python3 adapters/gmail_local_adapter.py map --query "in:inbox" --max-messages 500 --out-dir out
```

## Verification

```bash
cargo build --release
python3 -m unittest discover -s tests -v   # 29/29 E2E acceptance checks (build the wheel first: python -m build --wheel --outdir dist)
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
