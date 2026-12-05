"""The capability registry. IMPLEMENTED requires a named test that exists and the test suite checks that."""

CAPABILITIES = [
    # name, status, tests (module.Class.method) that cover it
    ("goal ledger (add, list, show, cancel)", "IMPLEMENTED", ["tests.test_goals.TestGoals.test_add_and_list", "tests.test_goals.TestGoals.test_cancel"]),
    ("persistent state across restarts (SQLite)", "IMPLEMENTED", ["tests.test_store.TestStore.test_restart_persistence", "tests.test_interpret.TestContract.test_goal_and_decision_survive_restart"]),
    ("checksummed migrations, with an honest backfill of old databases", "IMPLEMENTED", ["tests.test_store.TestStore.test_migration_checksum_mismatch", "tests.test_origin.TestOriginalInstruction.test_migration_backfills_old_database_honestly"]),
    ("external audit anchor (eon anchor, audit-verify --anchors): detects truncation, rebuild and replacement up to the last anchor", "IMPLEMENTED",
     ["tests.test_anchor.TestAnchor.test_truncation_caught", "tests.test_anchor.TestAnchor.test_edit_with_recompute_is_caught_by_the_anchor",
      "tests.test_anchor.TestAnchor.test_rebuild_with_id_counter_reset_caught", "tests.test_anchor.TestAnchor.test_replacement_by_a_different_database_caught"]),
    ("original instruction and provenance kept on every goal, append-only", "IMPLEMENTED", ["tests.test_origin.TestOriginalInstruction.test_interpreted_goal_keeps_original_and_provenance", "tests.test_origin.TestOriginalInstruction.test_generated_text_and_original_disagree", "tests.test_origin.TestOriginalInstruction.test_origin_is_append_only"]),
    ("security boundary: goals only through the user's command or a validated interpretation", "IMPLEMENTED", ["tests.test_security_boundary.TestSecurityBoundary.test_only_two_call_sites_create_goals", "tests.test_security_boundary.TestSecurityBoundary.test_add_goal_is_reached_only_with_validated_spec", "tests.test_security_boundary.TestSecurityBoundary.test_dangerous_actions_never_validate_whatever_the_confidence"]),
    ("an instruction part EON cannot honour is never silently dropped: time of day is refused with a question, stray fields are reported", "IMPLEMENTED",
     ["tests.test_discarded.TestDiscarded.test_time_hint_is_never_accepted_and_dropped", "tests.test_discarded.TestDiscarded.test_every_nonnull_field_is_used_or_reported",
      "tests.test_discarded.TestDiscarded.test_discard_notice_still_shown_for_stray_fields"]),
    ("evidence retention: the raw response behind every check is kept with its url, time, size and sha256 (eon evidence list, verify, stats, export)", "IMPLEMENTED",
     ["tests.test_evidence.TestEvidence.test_raw_bytes_are_kept_exactly", "tests.test_evidence.TestEvidence.test_verify_passes_on_untouched_evidence",
      "tests.test_evidence.TestEvidence.test_tampered_payload_is_caught_by_the_hash", "tests.test_evidence.TestEvidence.test_tamper_with_recomputed_hash_is_caught_by_the_audit_row",
      "tests.test_evidence.TestEvidence.test_changed_item_list_is_caught", "tests.test_evidence.TestEvidence.test_unreadable_response_is_still_kept",
      "tests.test_evidence.TestEvidence.test_export_gives_bytes_anyone_can_hash", "tests.test_evidence.TestEvidence.test_nothing_is_deleted"]),
    ("time-of-day scheduling", "PLANNED", []),
    ("browser demo (Pyodide, IndexedDB)", "CODE_ONLY", []),
    ("hash-chained audit log with tamper detection", "IMPLEMENTED", ["tests.test_store.TestStore.test_audit_tamper_detected"]),
    ("watch tool: Hacker News, Wikipedia page history, RSS/Atom feeds", "IMPLEMENTED", ["tests.test_watch.TestWatch.test_hn", "tests.test_watch.TestWatch.test_feed_rss", "tests.test_watch.TestWatch.test_wikipedia"]),
    ("tick: predict before act, measure, record", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_prediction_precedes_action", "tests.test_pipeline.TestPipeline.test_second_tick_reports_only_new"]),
    ("failed fetch recorded honestly, stored list unchanged", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_failure_is_reported_and_state_unchanged"]),
    ("interrupted action recovery (marked INTERRUPTED, never retried)", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_interrupted_action_recovered"]),
    ("report: Did / Found / Needs you", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_second_tick_reports_only_new"]),
    ("interpretation contract: agent validates every model output before any goal exists (tested with MOCK model outputs only)", "IMPLEMENTED",
     ["tests.test_interpret.TestContract.test_valid_creates_correct_goal", "tests.test_interpret.TestContract.test_confidence_cannot_authorize",
      "tests.test_interpret.TestContract.test_hostile_outputs_do_not_touch_history"]),
    ("corrupted goal state is blocked, never executed", "IMPLEMENTED", ["tests.test_interpret.TestContract.test_corrupt_goal_row_is_blocked_not_run"]),
    ("real trained model connected to the agent", "PLANNED", []),
    ("language-model planning or reasoning", "PLANNED", []),
    ("natural-language goal parsing", "PLANNED", []),
    ("approval queue for consequential actions", "PLANNED", []),
    ("sandboxed shell tool", "PLANNED", []),
    ("memory contradiction detection and versioning", "PLANNED", []),
    ("self-improvement proposals", "PLANNED", []),
]


# Known weaknesses, written next to the capability so a report cannot round up. A capability with a caveat is never "verified".
CAVEATS = {
    "hash-chained audit log with tamper detection": "detects edits to a past row only; deleting the last rows or rebuilding the chain is not detected (design/AUDIT_ANCHOR_DESIGN.md)",
    "watch tool: Hacker News, Wikipedia page history, RSS/Atom feeds": "suite uses a fake fetcher; the live network path was checked by hand, not by a test, and a source format change makes a check fail",
    "interpretation contract: agent validates every model output before any goal exists (tested with MOCK model outputs only)": "no real model has ever produced an output; the validator refuses a time of day with a question",
    "browser demo (Pyodide, IndexedDB)": "checked by tools/demo_browser_test.mjs (headless Chrome), a script that is not part of the unit suite or CI",
    "external audit anchor (eon anchor, audit-verify --anchors): detects truncation, rebuild and replacement up to the last anchor": "protects nothing written after the newest anchor, nothing if the attacker controls the anchor store, and no automatic anchoring runs (design/AUDIT_ANCHOR_DESIGN.md)",
    "corrupted goal state is blocked, never executed": "covers invalid source, argument and interval only",
    "evidence retention: the raw response behind every check is kept with its url, time, size and sha256 (eon evidence list, verify, stats, export)": "proves the stored copy is unchanged since the fetch, not that the source was truthful or that the report text followed from it; an attacker who rewrites the evidence row and the audit chain is only caught by an anchor taken before the edit; HTTP status and headers are not kept; nothing is ever deleted, so the state directory grows about 3 MB per goal per month at hourly checks (design/EVIDENCE_RETENTION.md)",
}
