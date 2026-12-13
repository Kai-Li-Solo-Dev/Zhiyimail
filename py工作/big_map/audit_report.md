[PASS] kp-audit big_map (107.0s)

0. Spec Self-Contradictions & Precision Traps:
- No internal contradictions found.
- Float precision: `share_pct` uses `round(..., 1)`, which is safe for display.
- Boundary rules: `is_domain_scope_complete` correctly handles `scan_complete` as a strict `is True` check. `_year_counts` correctly handles truthy values for years.
- `structure_map.md` `## 0. Usage` confirms `map` is `MAP_ONLY` and `can_generate_cleanup_plan=false`, which is strictly enforced in `spec.md` REQ-4.

1. Field / Naming / Spec Drift:
- No drift detected. `classify_metadata_row` output keys align with `build_big_map_summary` and `build_subscriptions_summary` requirements.

2. Redundancy or Over-Engineering:
- Logic is modular. `_bucket_a` and `_bucket_b` correctly decompose the `rough_bucket` logic to maintain CC limits.

3. Business Logic / Mutual-Exclusion Bugs:
- `compute_pending_ids` correctly uses a `seen` set to maintain order while ensuring uniqueness.
- `is_domain_scope_complete` correctly implements the Fail-Closed logic for partial scans.
- `_top_domains` handles `total=0` to avoid division by zero.
- `render_rescue_markdown` correctly distinguishes between `review` (rule-based) and `phish` (auth-fail based) as per `structure_map.md` P2.

4. Missing Critical Edge-Case Tests:
- `compute_pending_ids` covers `None` inputs and duplicates.
- `is_domain_scope_complete` covers `None` query and non-boolean `scan_complete`.
- `classify_metadata_row` covers non-integer years and missing labels.
- `build_big_map_summary` covers `target_total=0` and `top_n=0`.
- `build_subscriptions_summary` covers `None` rows and mixed `has_list_unsubscribe` states.
- `render_rescue_markdown` covers `None` records and `None` origin folders.

5. Requirement-by-Requirement Audit:
REQ-1: PASS - `compute_pending_ids` implements order preservation, `done` exclusion, and `seen` de-duplication.
REQ-2: PASS - `is_domain_scope_complete` enforces `scan_complete is True` and checks for 4 specific time-truncation keywords.
REQ-3: PASS - `classify_metadata_row` correctly parses addresses, calculates `is_old_2y` (year > 0 and diff >= 2), and uses the 8-bucket priority logic.
REQ-4: PASS - `build_big_map_summary` enforces `MAP_ONLY` and `can_generate_cleanup_plan=False`, calculates all required stats, and `render_big_map_markdown` includes all required headers and ⚠️ warnings.
REQ-5: PASS - `build_subscriptions_summary` filters by `has_list_unsubscribe`, groups by `from_addr`, and sets `requires_check_before_auto_archive=True`.
REQ-6: PASS - `render_rescue_markdown` sorts by `message_id`, filters into 3 categories, and correctly maps `[SPAM]/[TRASH]` and `auth=fail`.

VERDICT: PASS

---
Next: `zhiyi build-unit /home/kai/products/zhiyimail/py工作/big_map`
[MAINTAINER CHECK]: NEVER hand-write unit core code — run `build-unit` so the blind Code Builder + AST simplicity gate prove every function.
