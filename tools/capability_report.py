"""Classifies every capability from the code and the tests. Run from the repo root: python3 tools/capability_report.py
Bucket 1 Implemented and verified: status IMPLEMENTED, two or more named tests, all of them exist and PASS, no caveat.
Bucket 2 Implemented but incompletely verified: status IMPLEMENTED, tests pass, but only one test or a recorded caveat.
Bucket 3 Planned or unavailable: status PLANNED, or IMPLEMENTED with no test, or a named test that is missing or fails.
Nothing is rounded up: no test, no bucket 1 or 2."""
import io
import sys
import unittest

sys.path.insert(0, ".")
from eon.capabilities import CAPABILITIES, CAVEATS

def run(test_id):
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(test_id)
    except Exception as e:
        return "MISSING", str(e).splitlines()[-1][:80]
    if suite.countTestCases() != 1:
        return "MISSING", "name does not resolve to exactly one test"
    r = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
    return ("PASS", "") if r.wasSuccessful() else ("FAIL", "")

buckets = {1: [], 2: [], 3: []}
for name, status, tests in CAPABILITIES:
    results = [(t, *run(t)) for t in tests]
    ok = bool(tests) and all(r[1] == "PASS" for r in results)
    caveat = CAVEATS.get(name)
    if status == "CODE_ONLY":
        b, why = 3, "code exists but no unit test is named for it"
    elif status != "IMPLEMENTED":
        b, why = 3, "planned, no code"
    elif not tests:
        b, why = 3, "code exists but no test is named for it"
    elif not ok:
        b, why = 3, "a named test is missing or failing"
    elif caveat:
        b, why = 2, caveat
    elif len(tests) < 2:
        b, why = 2, "only one test covers it"
    else:
        b, why = 1, ""
    if status == "CODE_ONLY" and caveat:
        why += "; " + caveat
    buckets[b].append((name, results, why))

titles = {1: "Implemented and verified", 2: "Implemented but incompletely verified", 3: "Planned or unavailable"}
for b in (1, 2, 3):
    print(f"## {titles[b]} ({len(buckets[b])})")
    for name, results, why in buckets[b]:
        print(f"- {name}")
        for t, res, note in results:
            print(f"    {res:7s} {t}")
        if why:
            print(f"    note: {why}")
    print()
