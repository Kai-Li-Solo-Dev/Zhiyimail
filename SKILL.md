---
name: zhiyimail
description: Fail-closed local Gmail/IMAP assistant for AI agents. Use when the user asks to analyze their inbox, clean old ads/promos/social/GitHub notifications, list unwanted subscriptions, or rescue important emails from SPAM/TRASH. Runs a deterministic Rust hard-protection core (never permanently deletes; always reversible via JSONL WAL).
---

# zhiyimail — Fail-Closed Email Guardrail for AI Agents

`zhiyimail` lets an AI agent inspect, triage, and safely archive/label large Gmail/IMAP mailboxes (up to 200,000+ emails) without burning context tokens or risking false deletions.

## Safety Invariants (MUST FOLLOW)

1. **Read-Only First**: Always start with `zhiyimail overview` or `zhiyimail check`. These use `BODY.PEEK` (never marks unread emails as read, zero writes).
2. **MAP_ONLY Never Deletes**: `BIG_MAP.md` is a metadata-only overview. Always run `zhiyimail check "<query>"` (full-body Rust 4-gate scan) before building any cleanup plan.
3. **Human Approval Gate**: Present the summary from `DECISIONS.md` (`Block` count, `Pass` count, and each `CARD-XX`) to the user and get explicit approval before running `zhiyimail apply`.
4. **Dry-Run Before Apply**: Always run `zhiyimail apply --plan <path> --dry-run` first, verify the op count, then run `zhiyimail apply`.
5. **Reversible Only**: `zhiyimail` never permanently deletes messages. Every `apply` writes a per-message `fsync` JSONL WAL; if anything looks wrong, run `zhiyimail undo --wal <wal_path>`.
6. **Protect Credentials**: Never print or read `~/.config/zhiyimail/credentials.env` or `.env.local`.

## One-Time Login (Guide the User If Not Logged In)

If `~/.config/zhiyimail/credentials.env` does not exist yet, guide the user through this 30-second setup (no Google Cloud Console needed):
1. Ensure Gmail **2-Step Verification** is enabled and **IMAP** is enabled in Gmail Settings (`Settings -> Forwarding and POP/IMAP -> Enable IMAP`).
2. Open `https://myaccount.google.com/apppasswords`, type `zhiyimail`, click **Create**, and copy the 16-character App Password (can be revoked anytime).
3. Run once in their terminal:
   ```bash
   zhiyimail login
   ```
   Enter their full Gmail address (including `@gmail.com`) and the 16-character App Password.

## Standard Commands

### 1. Full Read-Only Overview (Map + Subscriptions + Spam/Trash Rescue)
```bash
zhiyimail overview --max-messages 500 --rescue-max 100
```
Outputs (default `out/` directory inside the zhiyimail folder, or `--out-dir <dir>`):
- `BIG_MAP.md` — Rough category counts, Top sender domains (with 2y+ old counts & drill-down queries), year hot zones (`MAP_ONLY`).
- `SUBS.md` — Deduplicated per-sender subscription list with safe unsubscribe links and dual-purpose (`⚠️`) warnings.
- `RESCUE.md` — Important emails caught in `SPAM`/`TRASH` (separated from `auth=fail` phishing suspects).

### 2. Targeted Full-Body Check (Layer 2 Drill-Down)
Pick a domain or slice from `BIG_MAP.md` and run the deterministic Rust core (`zhiyimail-core`):
```bash
zhiyimail check "from:github.com" --max-messages 200 --min-age-days 0 --out-dir ./out_slice
```
Read `./out_slice/DECISIONS.md` and report to the user:
- Hard-protected emails (`Block` — e.g. 2FA recovery codes, invoices, bank charges, `.gov`, replied threads).
- Deterministic `Pass` ads.
- Each `CARD-XX` (`sender`, `count`, `review_tier`, `dual_purpose_warning`, sample subjects).

### 3. Plan, Dry-Run, Apply, and Undo
After the user approves specific cards (e.g. `CARD-01`):
```bash
zhiyimail plan --out-dir ./out_slice --approve-cards "CARD-01"
zhiyimail apply --plan ./out_slice/cleanup_plan.json --dry-run
zhiyimail apply --plan ./out_slice/cleanup_plan.json
```
To revert any applied batch:
```bash
zhiyimail undo --wal ./out_slice/cleanup_plan.wal.jsonl
```
