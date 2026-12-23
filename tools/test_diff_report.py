#!/usr/bin/env python3
"""Checks for tools/diff_report.py, over synthetic runs.

A real run cannot reach the branches that matter most yet: with three of the
five lifecycles inexpressible, no real run is ever claimable, so "prints N/N
exactly when there are no holes" would be untested if it were only ever fed
real artifacts. These build the runs instead -- a manifest covering the whole
model, workers whose lines say exactly what each check needs -- and assert the
state, the route and the claim.

Plain asserts and a count, like the C suites; no test framework is a dependency.
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import diff_report
from coverage_matrix import Case, enumerate_model

CELLS, _ = enumerate_model()
FULL = {f"{i:032x}": cell for i, cell in enumerate(CELLS)}
DIRECT = {k: c for k, c in FULL.items() if c.lifecycle == "direct"}
SENT = {"physical": "a" * 32, "logical": "b" * 32}


def line(case_id: str, status: str = "accepted", **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "case": f"corpus/a/{case_id}.abicase",
        "id": case_id,
        "status": status,
        "detail": "",
        "observer": {"violations": 0, "outstanding": 0},
        "digest": {"ver": 1, "sent": dict(SENT), "received": dict(SENT)},
    }
    out.update(extra)
    return out


def worker(
    lines: list[dict[str, Any]], name: str = "w", suspect: str | None = None
) -> dict[str, Any]:
    return {
        "name": name,
        "header": {"worker_protocol": 1, "consumer": name},
        "lines": lines,
        "suspect": suspect,
        "protocol_errors": [],
    }


def run(
    manifest: dict[str, Case], lines: list[dict[str, Any]], limits: Any = (), **kw: Any
) -> dict[str, Any]:
    return diff_report.build(CELLS, manifest, [worker(lines, **kw)], list(limits))


def cell_record(report: dict[str, Any], case_id: str) -> dict[str, Any]:
    return next(c for c in report["cells"] if c["case_id"] == case_id)["consumers"]["w"]


def first(manifest: dict[str, Case], pred: Callable[[Case], bool]) -> str:
    return next(k for k, c in manifest.items() if pred(c))


EITHER = first(DIRECT, lambda c: c.offset != "0" and c.length != "zero")
ACCEPT = first(DIRECT, lambda c: c.offset == "0" and c.alignment == "natural")


def test_full_clean_run_is_claimable() -> None:
    report = run(FULL, [line(k) for k in FULL])
    assert report["claim"]["claimable"], report["claim"]
    assert report["claim"]["text"].endswith(f": {len(CELLS)}/{len(CELLS)}")
    assert "`coverage_model_ver` 2" in report["claim"]["text"]
    assert report["consumers"]["w"]["states"]["agree"] == len(CELLS)


def test_the_claim_is_per_consumer() -> None:
    # One consumer runs the whole model, another stops early: the first can make
    # the claim, the second cannot, and the run as a whole cannot either.
    complete = worker([line(k) for k in FULL], name="whole")
    partial = worker([line(k) for k in list(FULL)[:10]], name="part")
    report = diff_report.build(CELLS, FULL, [complete, partial], [])
    mine = report["claim"]["per_consumer"]
    assert mine["whole"]["claimable"] and mine["whole"]["disagree"] == 0, mine["whole"]
    assert not mine["part"]["claimable"] and mine["part"]["text"] is None, mine["part"]
    assert not report["claim"]["claimable"]


def test_a_test_instrument_never_claims() -> None:
    faulty = worker([line(k) for k in FULL], name="planted")
    faulty["header"] = {"worker_protocol": 1, "consumer": "faulty"}
    report = diff_report.build(CELLS, FULL, [faulty], [])
    mine = report["claim"]["per_consumer"]["planted"]
    assert mine["instrument"] and not mine["claimable"] and mine["text"] is None, mine


def test_inexpressible_cells_block_the_claim() -> None:
    report = run(DIRECT, [line(k) for k in DIRECT])
    states = report["consumers"]["w"]["states"]
    assert states["inexpressible"] == len(CELLS) - len(DIRECT), states
    assert not report["claim"]["claimable"] and report["claim"]["text"] is None


def test_a_worker_killed_mid_run_is_not_n_over_n() -> None:
    ids = list(FULL)
    dead = ids[40]
    report = run(FULL, [line(k) for k in ids[:40]], suspect=f"corpus/a\\{dead}.abicase")
    assert not report["claim"]["claimable"]
    states = report["consumers"]["w"]["states"]
    assert states["not-run"] == len(ids) - 40, states
    record = cell_record(report, dead)
    assert record["state"] == "not-run" and record["route"] == "defect", record
    assert [d["case_id"] for d in report["defects"]] == [dead]


def test_a_planted_logical_mismatch_is_a_disagreement() -> None:
    lines = [line(k) for k in FULL]
    lines[7]["digest"]["received"]["logical"] = "c" * 32
    report = run(FULL, lines)
    record = cell_record(report, lines[7]["id"])
    assert record["state"] == "disagree" and "silent divergence" in record["reason"], record
    assert len(report["defects"]) == 1


def test_a_received_that_could_not_be_digested_is_not_run() -> None:
    # The consumer handed something back and the digest could not read it -- a
    # struct child shorter than its parent, say. Nothing was compared, so the
    # cell has no verdict: not an agreement, and not claimable.
    lines = [line(k) for k in FULL]
    del lines[5]["digest"]["received"]
    lines[5]["digest"]["received_error"] = "window [0,+3) escapes an array of length 2"
    report = run(FULL, lines)
    record = cell_record(report, lines[5]["id"])
    assert record["state"] == "not-run" and "could not be digested" in record["reason"], record
    assert not report["claim"]["claimable"]


def test_a_consumer_that_hands_nothing_back_still_agrees() -> None:
    # No `received` and no `received_error`: absent, as the null worker and
    # the validator report. That is not a failed comparison.
    lines = [line(k) for k in FULL]
    for entry in lines:
        del entry["digest"]["received"]
    report = run(FULL, lines)
    assert report["consumers"]["w"]["states"]["agree"] == len(FULL), report["consumers"]
    assert report["claim"]["claimable"]


def test_a_missing_received_from_a_worker_that_hands_back_is_not_run() -> None:
    # The header says the consumer returns the data, so a line without either
    # half lost its evidence: nothing was compared, and it is not an agreement.
    lines = [line(k) for k in FULL]
    del lines[9]["digest"]["received"]
    w = worker(lines)
    w["header"]["hands_back"] = True
    report = diff_report.build(CELLS, FULL, [w], [])
    record = cell_record(report, lines[9]["id"])
    assert record["state"] == "not-run" and "no received digest" in record["reason"], record
    assert report["consumers"]["w"]["states"]["not-run"] == 1, report["consumers"]
    assert not report["claim"]["claimable"]


def test_a_physical_only_change_is_representation_not_defect() -> None:
    lines = [line(k) for k in FULL]
    lines[3]["digest"]["received"]["physical"] = "d" * 32
    report = run(FULL, lines)
    record = cell_record(report, lines[3]["id"])
    assert record["state"] == "agree" and record["route"] == "representation", record
    assert not report["defects"]


def test_an_undocumented_either_rejection_goes_to_review() -> None:
    lines = [line(k) for k in DIRECT]
    target = next(x for x in lines if x["id"] == EITHER)
    target.update(status="rejected", detail="First offset 7 is larger than values length 0")
    report = run(DIRECT, lines)
    record = cell_record(report, EITHER)
    assert record["state"] == "agree" and record["route"] == "undocumented", record
    assert not report["compatibility"] and len(report["undocumented_limits"]) == 1
    assert report["review"][0]["cells"] == 1
    assert "First offset N" in report["review"][0]["rejection"]


def test_a_documented_either_rejection_is_compatibility() -> None:
    lines = [line(k) for k in DIRECT]
    next(x for x in lines if x["id"] == EITHER).update(status="rejected", detail="no offsets")
    limit = {
        "consumer": "w",
        "dimension": "offset",
        "values": ["1", "7", "8", "9"],
        "source": "https://example.invalid/doc",
        "quote": "Non-zero offsets are not supported.",
    }
    report = run(DIRECT, lines, [limit])
    record = cell_record(report, EITHER)
    assert record["route"] == "compatibility", record
    assert not report["review"]


def test_a_documented_limit_whose_detail_does_not_match_is_not_used() -> None:
    lines = [line(k) for k in DIRECT]
    next(x for x in lines if x["id"] == EITHER).update(status="rejected", detail="out of bounds")
    limit = {
        "consumer": "w",
        "dimension": "offset",
        "values": ["1", "7", "8", "9"],
        "detail": "offset.*not supported",
        "source": "https://example.invalid/doc",
        "quote": "Non-zero offsets are not supported.",
    }
    report = run(DIRECT, lines, [limit])
    assert cell_record(report, EITHER)["route"] == "undocumented"


def test_rejecting_an_accept_cell_is_a_defect() -> None:
    lines = [line(k) for k in DIRECT]
    next(x for x in lines if x["id"] == ACCEPT).update(status="rejected", detail="nope")
    report = run(DIRECT, lines)
    record = cell_record(report, ACCEPT)
    assert record["state"] == "disagree" and record["route"] == "defect", record


def test_a_type_limit_covers_an_accept_cell() -> None:
    lines = [line(k) for k in DIRECT]
    kind = DIRECT[ACCEPT].type
    next(x for x in lines if x["id"] == ACCEPT).update(status="rejected", detail="unsupported")
    limit = {
        "consumer": "w",
        "dimension": "type",
        "values": [kind],
        "source": "https://example.invalid/types",
        "quote": f"{kind} is not supported.",
    }
    report = run(DIRECT, lines, [limit])
    assert cell_record(report, ACCEPT)["route"] == "compatibility"


def test_a_changed_digest_is_a_defect_even_on_a_rejected_cell() -> None:
    # A stream can hand back a batch and refuse a later one.
    changed = {"ver": 1, "sent": dict(SENT), "received": {**SENT, "logical": "c" * 32}}
    report = run(DIRECT, [line(EITHER, "rejected", detail="later batch", digest=changed)])
    assert cell_record(report, EITHER)["state"] == "disagree"
    same = run(DIRECT, [line(EITHER, "rejected", detail="later batch")])
    assert cell_record(same, EITHER)["state"] == "agree"


def test_a_panic_is_a_defect_even_on_an_either_cell() -> None:
    lines = [line(k) for k in DIRECT]
    next(x for x in lines if x["id"] == EITHER).update(
        status="rejected", detail="PanicException", panicked=True
    )
    report = run(DIRECT, lines)
    assert cell_record(report, EITHER)["route"] == "defect"


def test_outstanding_bytes_are_a_leak_only_with_no_live_capsule() -> None:
    lines = [line(k) for k in DIRECT]
    lines[0]["observer"] = {"violations": 0, "outstanding": 64, "capsules_outstanding": 0}
    lines[1]["observer"] = {"violations": 0, "outstanding": 64, "capsules_outstanding": 1}
    report = run(DIRECT, lines)
    assert cell_record(report, lines[0]["id"])["route"] == "defect"
    assert cell_record(report, lines[1]["id"])["state"] == "agree"


def test_a_lifecycle_violation_is_a_defect() -> None:
    lines = [line(k) for k in DIRECT]
    lines[0]["lifecycle"] = {"incomplete": False, "violations": ["never-released array /"]}
    report = run(DIRECT, lines)
    record = cell_record(report, lines[0]["id"])
    assert record["route"] == "defect" and "never-released" in record["reason"], record


def test_a_truncated_lifecycle_log_is_not_run() -> None:
    lines = [line(k) for k in FULL]
    lines[0]["lifecycle"] = {"incomplete": True, "violations": []}
    report = run(FULL, lines)
    assert cell_record(report, lines[0]["id"])["state"] == "not-run"
    assert not report["claim"]["claimable"]


def test_a_harness_error_is_not_run() -> None:
    lines = [line(k) for k in FULL]
    lines[0].update(status="error", detail="decode failed")
    report = run(FULL, lines)
    assert cell_record(report, lines[0]["id"])["state"] == "not-run"
    assert not report["claim"]["claimable"]


def test_malformed_limits_are_refused() -> None:
    bad = [
        'consumer = "w"',  # not a [[limit]] table at all: ignored, not refused
        '[[limit]]\nconsumer="w"\ndimension="nulls"\nvalues=["all"]\nsource="s"\nquote="q"',
        '[[limit]]\nconsumer="w"\ndimension="offset"\nvalues=["0"]\nsource="s"\nquote="q"',
        '[[limit]]\nconsumer="w"\ndimension="offset"\nvalues=["1"]\nsource="s"',
    ]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "limits.toml"
        path.write_text(bad[0], encoding="utf-8")
        assert diff_report.load_limits(path) == []
        for text in bad[1:]:
            path.write_text(text, encoding="utf-8")
            try:
                diff_report.load_limits(path)
            except SystemExit:
                continue
            raise AssertionError(f"accepted a malformed limit:\n{text}")


def test_the_shipped_limits_file_parses() -> None:
    diff_report.load_limits(diff_report.LIMITS)


STREAMS = ("streamed", "early-release", "EOF")


def expect(report: dict[str, Any], expected: dict[str, Any]) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return diff_report.check_expected(report, expected)


NO_STREAMS = {"w": {"unrun": list(STREAMS), "why": "no stream import"}}


def test_expected_passes_a_clean_run() -> None:
    assert expect(run(FULL, [line(k) for k in FULL]), {}) == 0


def test_expected_allows_only_the_declared_unrun_lifecycles() -> None:
    ran = [line(k) for k, c in FULL.items() if c.lifecycle not in STREAMS]
    assert expect(run(FULL, ran), NO_STREAMS) == 0
    # The same run with nothing declared, and with one more cell missing.
    assert expect(run(FULL, ran), {}) == 1
    assert expect(run(FULL, ran[1:]), NO_STREAMS) == 1


def test_expected_fails_an_unlisted_disagreement_and_passes_a_listed_one() -> None:
    lines = [line(k) for k in FULL]
    lines[7]["digest"]["received"]["logical"] = "c" * 32
    report = run(FULL, lines)
    assert expect(report, {}) == 1
    listed = {"w": {"disagree": [lines[7]["id"]], "why": "a filed finding"}}
    assert expect(report, listed) == 0


def test_expected_fails_a_crash_even_in_an_unrun_lifecycle() -> None:
    ids = [k for k, c in FULL.items() if c.lifecycle not in STREAMS]
    dead = first(FULL, lambda c: c.lifecycle == "streamed")
    report = run(FULL, [line(k) for k in ids], suspect=f"corpus/a/{dead}.abicase")
    assert expect(report, NO_STREAMS) == 1


def test_expected_only_notes_what_got_better() -> None:
    # A consumer that starts taking streams, a finding that gets fixed: stale
    # entries, never a failure, or the check fails the day a finding is fixed.
    listed = {"w": {**NO_STREAMS["w"], "disagree": [next(iter(FULL))]}}
    assert expect(run(FULL, [line(k) for k in FULL]), listed) == 0


CHILD = "child-released-by-consumer schema /0/"
KNOWN = {"w": {"lifecycle": ["child-released-by-consumer schema"], "why": "a filed finding"}}


def broken(case_id: str, *found: str, **extra: Any) -> dict[str, Any]:
    """A line whose consumer released a child, as the observer also counts."""
    lifecycle = {"incomplete": False, "count": len(found), "violations": list(found)}
    out = line(case_id, lifecycle=lifecycle, observer={"violations": 1, "outstanding": 0})
    out.update(extra)
    return out


def test_expected_passes_a_known_lifecycle_finding_and_nothing_beside_it() -> None:
    ids = list(FULL)
    report = run(FULL, [broken(k, CHILD) for k in ids])
    assert cell_record(report, ids[0])["state"] == "disagree"
    assert expect(report, KNOWN) == 0
    assert expect(report, {}) == 1

    changed = {"ver": 1, "sent": dict(SENT), "received": {**SENT, "logical": "c" * 32}}
    both = cell_record(run(FULL, [broken(ids[0], CHILD, digest=changed)]), ids[0])
    assert "logical digest changed" in both["reason"]
    lost = {"ver": 1, "sent": dict(SENT), "received_error": "no memory"}
    leak = {"violations": 1, "outstanding": 64}
    more_children = {"violations": 2, "outstanding": 0}
    cut = {"incomplete": True, "count": 1, "violations": [CHILD]}
    uncounted = {"incomplete": False, "count": 2, "violations": [CHILD]}
    for bad in (
        broken(ids[0], CHILD, "released-twice schema /"),
        broken(ids[0], "child-released-by-consumer array /0/"),
        broken(ids[0], CHILD, digest=changed),
        broken(ids[0], CHILD, digest=lost),
        broken(ids[0], CHILD, observer=leak),
        broken(ids[0], CHILD, observer=more_children),
        broken(ids[0], CHILD, lifecycle=cut),
        broken(ids[0], CHILD, lifecycle=uncounted),
        broken(ids[0], CHILD, panicked=True),
        broken(ACCEPT, CHILD, status="rejected"),
        broken(EITHER, CHILD, status="rejected", digest=changed),
    ):
        lines = [bad if k == bad["id"] else broken(k, CHILD) for k in ids]
        assert expect(run(FULL, lines), KNOWN) == 1, bad


def test_expected_notes_a_known_lifecycle_finding_that_is_gone() -> None:
    def notes(lines: list[dict[str, Any]]) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert diff_report.check_expected(run(FULL, lines), KNOWN) == 0
        return out.getvalue()

    assert "stale" in notes([line(k) for k in FULL])
    assert "stale" not in notes([broken(k, CHILD) for k in FULL])


def test_an_instrument_is_not_held_to_expectations() -> None:
    lines = [line(k) for k in FULL]
    lines[7]["digest"]["received"]["logical"] = "c" * 32
    faulty = worker(lines)
    faulty["header"] = {"worker_protocol": 1, "consumer": "faulty"}
    report = diff_report.build(CELLS, FULL, [faulty], [])
    assert expect(report, {}) == 0


def test_malformed_expectations_are_refused() -> None:
    for text in (
        '[consumer.x]\nunrun = ["streamed"]\n',
        '[consumer.x]\nunrun = ["sideways"]\nwhy = "?"\n',
        '[consumer.x]\ndisagree = ["00"]\n',
        '[consumer.x]\nlifecycle = ["released-twice schema"]\n',
        '[consumer.x]\nlifecycle = ["released-thrice schema"]\nwhy = "?"\n',
        '[consumer.x]\nwhy = "?"\nunrn = ["EOF"]\n',
    ):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "e.toml"
            path.write_text(text, encoding="utf-8")
            try:
                diff_report.load_expected(path)
            except SystemExit:
                continue
            raise AssertionError(f"accepted malformed expectations:\n{text}")


def test_the_shipped_expectations_file_parses() -> None:
    diff_report.load_expected(diff_report.EXPECTED)


def main() -> int:
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    failures = 0
    for name, fn in tests:
        try:
            fn()
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
    print(f"{len(tests)} checks, {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
