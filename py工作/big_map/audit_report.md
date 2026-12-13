[PASS] kp-audit big_map (106.8s)

0. Spec Self-Contradictions & Precision Traps:
- No internal contradictions found.
- `is_domain_scope_complete` correctly handles the `scan_complete is not True` requirement (ensuring `1` or `None` returns `False`).
- `classify_metadata_row` correctly implements the `int(year) > 0` check before calculating `is_old_2y`.
- `rough_bucket` priority is strictly maintained by the sequential execution of `_bucket_a` then `_bucket_b`.

1. Field / Naming / Spec Drift:
- No drift detected. All fields in `build_big_map_summary`, `build_subscriptions_summary`, and `render_rescue_markdown` match the `spec.md` definitions.

2. Redundancy or Over-Engineering:
- The use of `_bucket_a` and `_bucket_b` is a clean way to manage the 8-bucket priority without creating a massive nested `if-else` block.

3. Business Logic / Mutual-Exclusion Bugs:
- `compute_pending_ids`: Correctly preserves order and handles de-duplication of the input list while excluding `done_ids`.
- `_domain_stats`: Correctly handles `(unknown)` for missing domains and `dual` prefix detection.
- `_top_domains`: Correctly handles `share_pct` division by zero and `year_span` formatting for 0, 1, and >1 years.
- `build_subscriptions_summary`: Correctly groups by `(from_addr, unsubscribe_url)` and sorts by `-count` then alphabetical order.

4. Missing Critical Edge-Case Tests:
- `compute_pending_ids`: Test with `all_ids` containing duplicates not in `done_ids` (should keep first).
- `is_domain_scope_complete`: Test with `scan_complete=1` (should return `False`).
- `classify_metadata_row`: Test with `year` as a non-numeric string (should default to 0).
- `build_big_map_summary`: Test with `target_total=0` (should result in `complete=True`).
- `render_rescue_markdown`: Test with `records` containing `phishing_suspect=1` (should be ignored as it requires `True`).

5. Requirement-by-Requirement Audit:
REQ-1: PASS - `compute_pending_ids` in `design.md` preserves order, excludes `done_ids`, and de-duplicates `all_ids`.
REQ-2: PASS - `is_domain_scope_complete` in `design.md` implements `scan_complete is not True` check and keyword scanning.
REQ-3: PASS - `classify_metadata_row` in `design.md` implements `_parse_from_addr`, `is_old_2y` logic, and 8-bucket priority.
REQ-4: PASS - `build_big_map_summary` and `render_big_map_markdown` in `design.md` implement `MAP_ONLY`, stats, and Markdown rendering.
REQ-5: PASS - `build_subscriptions_summary` and `render_subscriptions_markdown` in `design.md` implement filtering, grouping, and `dual_purpose_warning`.
REQ-6: PASS - `render_rescue_markdown` in `design.md` implements sorting, 3-zone stats, and specific labels.

VERDICT: PASS

---
Next: `zhiyi build-unit /home/kai/products/zhiyimail/py工作/big_map`
[MAINTAINER CHECK]: NEVER hand-write unit core code — run `build-unit` so the blind Code Builder + AST simplicity gate prove every function.
