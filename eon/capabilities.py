"""The capability registry. IMPLEMENTED requires a named test that exists and the test suite checks that."""

CAPABILITIES = [
    # name, status, tests (module.Class.method) that cover it
    ("goal ledger (add, list, show, cancel)", "IMPLEMENTED", ["tests.test_goals.TestGoals.test_add_and_list", "tests.test_goals.TestGoals.test_cancel"]),
    ("persistent state across restarts (SQLite)", "IMPLEMENTED", ["tests.test_store.TestStore.test_restart_persistence"]),
    ("checksummed migrations", "IMPLEMENTED", ["tests.test_store.TestStore.test_migration_checksum_mismatch"]),
    ("hash-chained audit log with tamper detection", "IMPLEMENTED", ["tests.test_store.TestStore.test_audit_tamper_detected"]),
    ("watch tool: Hacker News, Wikipedia page history, RSS/Atom feeds", "IMPLEMENTED", ["tests.test_watch.TestWatch.test_hn", "tests.test_watch.TestWatch.test_feed_rss", "tests.test_watch.TestWatch.test_wikipedia"]),
    ("tick: predict before act, measure, record", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_prediction_precedes_action", "tests.test_pipeline.TestPipeline.test_second_tick_reports_only_new"]),
    ("failed fetch recorded honestly, stored list unchanged", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_failure_is_reported_and_state_unchanged"]),
    ("interrupted action recovery (marked INTERRUPTED, never retried)", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_interrupted_action_recovered"]),
    ("report: Did / Found / Needs you", "IMPLEMENTED", ["tests.test_pipeline.TestPipeline.test_second_tick_reports_only_new"]),
    ("language-model planning or reasoning", "PLANNED", []),
    ("natural-language goal parsing", "PLANNED", []),
    ("approval queue for consequential actions", "PLANNED", []),
    ("sandboxed shell tool", "PLANNED", []),
    ("memory contradiction detection and versioning", "PLANNED", []),
    ("self-improvement proposals", "PLANNED", []),
]
