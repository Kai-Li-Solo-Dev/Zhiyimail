[PASS] kp-audit imap_seam (97.0s)

0. Spec Self-Contradictions & Precision Traps: None found. The logic for `is_starred` (Gate 2/IMAP) and `user_replied` (Gate 2/IMAP) is consistent across `spec.md` and `design.md`. Boundary rules for `find_special_use_folder` (ASCII check + quoting) are clearly defined.

1. Field / Naming / Spec Drift: None. All fields in `parse_rfc822_text_to_core` match the `zhiyimail-core` contract.

2. Redundancy or Over-Engineering: None. The helper functions (`_split_imap_tokens`, `_normalize_label`, `_decode_part`, etc.) are necessary to satisfy the "zero I/O" and "pure stdlib" constraints while maintaining the complexity of RFC 2047/822.

3. Business Logic / Mutual-Exclusion Bugs:
- `parse_imap_meta_line`: The logic correctly handles the `\\Flagged` -> `STARRED` promotion by checking the raw `flags_str` before normalization, ensuring that even if `\\Flagged` isn't in the `labels` mapping, it triggers the `is_starred` flag and the subsequent `STARRED` label injection.
- `find_special_use_folder`: The regex `\(([^)]*)\)\s+"[^"]*"\s+(.+)$` correctly captures the folder name even if it contains spaces, and the fallback logic correctly handles the "quote if space/bracket" requirement.

4. Missing Critical Edge-Case Tests:
- `_parse_year_and_age`: Test cases cover `now` calculation, `None` date, and `ValueError` (invalid date string).
- `_pick_unsubscribe_url`: Test cases cover multiple targets (taking first secure), no brackets, and insecure-only targets.
- `_normalize_label`: Test cases cover both mapped and unmapped (with/without quotes) labels.

5. Requirement-by-Requirement Audit:
REQ-1: PASS - `decode_mime_header` implements `email.header.decode_header` with `errors="replace"` and `.strip()` as required.
REQ-2: PASS - `parse_imap_meta_line` uses regex for all 4 fields, implements the specific `\\Junk`/`\\Spam` mapping, and handles the `\\Flagged` -> `STARRED` promotion logic.
REQ-3: PASS - `find_special_use_folder` implements the regex match on `list_lines`, the `special_flag` lower-case check, and the ASCII-first fallback with conditional quoting.
REQ-4: PASS - `parse_rfc822_text_to_core` correctly orchestrates body extraction (with HTML fallback), auth status parsing, year/age calculation, and `user_replied` logic.

VERDICT: PASS

---
Next: `zhiyi build-unit /home/kai/products/zhiyimail/py工作/imap_seam`
[MAINTAINER CHECK]: NEVER hand-write unit core code — run `build-unit` so the blind Code Builder + AST simplicity gate prove every function.
