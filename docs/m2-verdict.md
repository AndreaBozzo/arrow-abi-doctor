# M2 verdict

**M2 succeeded on condition (A): a cross-consumer defect filed upstream and
accepted.** Condition (B) is not met.

The window was 90 days from the close of M1, from 2026-09-23 10:29 UTC to
2026-12-22 10:29 UTC, over `coverage_model_ver` 2 (N = 5650). (A) was already
met, so M2 was closed on 2026-12-21, some hours before the window's end.

## (A) A defect filed upstream and accepted

DuckDB's Arrow import read unaligned buffers through misaligned pointers
([duckdb/duckdb#26076](https://github.com/duckdb/duckdb/issues/26076)). On the
same Corpus A cells, Arrow C++ under the same sanitizers runs clean.

| Event | UTC |
|---|---|
| Filed | 2026-09-23 09:57 |
| M1 closed, window starts | 2026-09-23 10:29 |
| Labelled `reproduced` by DuckDB | 2026-09-25 |
| Fix merged ([#26271](https://github.com/duckdb/duckdb/pull/26271), through the combined [#27147](https://github.com/duckdb/duckdb/pull/27147)) | 2026-10-14 |
| Released in 2.0.0 | 2026-10-21 |
| Issue closed as completed | 2026-11-23 |

The report was filed 32 minutes before the window started. Everything that
makes it accepted happened inside the window, and (A) sets no date for the
filing, so it counts.

Not counted towards (A):

- **nanoarrow**
  ([apache/arrow-nanoarrow#945](https://github.com/apache/arrow-nanoarrow/issues/945)):
  accepted, fixed on 2026-09-25 and released in 0.10.0. It is a defect in the
  reference validator, not in one of the consumers being compared.
- **DuckDB, zero-length `memcpy`**
  ([comment on #26076](https://github.com/duckdb/duckdb/issues/26076#issuecomment-7922633841)):
  reported on 2026-12-21, with no answer yet.
- **arrow-rs**
  ([apache/arrow-rs#10910](https://github.com/apache/arrow-rs/issues/10910)):
  reported and fixed in August, before M1 closed.

## (B) No disagreement across all N cells

No consumer disagreed on any cell it ran, but not every cell was run. By
[coverage-matrix.md §4](coverage-matrix.md#4-what-a-coverage-claim-means), N/N
needs `not-run` at zero. From CI run 50870346982 (2026-12-21):

| Consumer | Agree | Disagree | Not run |
|---|---|---|---|
| Arrow C++ 25.0.1 | 5650 | 0 | 0 |
| pyarrow 27.0.0 | 5650 | 0 | 0 |
| DuckDB 2.0.1 | 3760 | 0 | 1890, no stream import in its C API |
| dataprof 0.16.0 | 5645 | 0 | 5, `profile()` cannot stop after the schema |

For Arrow C++ and pyarrow separately, the result is exhaustive over the finite
equivalence-class matrix defined in `docs/coverage-matrix.md`,
`coverage_model_ver` 2.

## Limits of this result

- **The defects are undefined behaviour, seen by sanitizers.** No real consumer
  returned different data. The planted divergence in CI (4,032 cells) shows that
  the comparison would have caught it on the cells that ran.
- **The voices are not all independent.** pyarrow wraps Arrow C++, so the
  independent importers are Arrow C++, DuckDB and arrow-rs (through dataprof).
- **DuckDB runs without UBSan's `nonnull-attribute` check**, because of the
  zero-length finding above.

## What follows

M3 opens: its tickets are #14, #19 and #20.
