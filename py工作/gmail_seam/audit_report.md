[PASS] kp-audit gmail_seam (86.2s)

0. Spec Self-Contradictions & Precision Traps: PASS
1. Field / Naming / Spec Drift: PASS
2. Redundancy or Over-Engineering: PASS
3. Business Logic / Mutual-Exclusion Bugs: PASS
4. Missing Critical Edge-Case Tests: PASS
5. Requirement-by-Requirement Audit:
REQ-1: PASS - `html_to_plain_text` correctly implements script/style/noscript removal, tag-to-newline conversion, and unescaping as specified.
REQ-2: PASS - `extract_body_and_attachments` handles recursive flattening, base64url padding/decoding, and the plain-then-html fallback logic without silent truncation.
REQ-3: PASS - `pick_unsubscribe_url` implements the safety hierarchy (https/mailto with dots) and correct fallback to first candidate or stripped raw.
REQ-4: PASS - `normalize_gmail_message` correctly integrates headers, labels, `sent_thread_ids` for `user_replied`, auth status, and age calculation.
REQ-5: PASS - `collect_custom_label_names` correctly filters the specified system labels and returns a sorted unique list.
REQ-6: PASS - `make_wal_record` and `compute_rollback_actions` implement the status validation and the reverse-order idempotency logic for rollback.

VERDICT: PASS

---
Next: `zhiyi build-unit /home/kai/products/zhiyimail/py工作/gmail_seam`
[MAINTAINER CHECK]: NEVER hand-write unit core code — run `build-unit` so the blind Code Builder + AST simplicity gate prove every function.
