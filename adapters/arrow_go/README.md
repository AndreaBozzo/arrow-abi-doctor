# arrow_go: Arrow Go behind the worker protocol

Arrow Go's `cdata` package imports the C Data and C Stream interfaces with code
of its own, shared with no other consumer here (issue #20).

| Consumer | What it does |
|---|---|
| `arrow-go` | `ImportCArrowSchema` + `ImportCRecordBatchWithSchema`, or `ImportCRecordReader` for a stream, then re-exports the batch |
| `arrow-go-full` | the same, with `array.ValidateFull` on every column before the export |

An import never validates by itself; `ValidateFull` is a call the user makes.
The two consumers keep "refused" apart from "refused when asked".

## Build and run

Needs Go and a C compiler. `go.mod` pins 18.9.0; `go-18.8.0.mod` and
`go-18.7.0.mod` pin the releases it is compared with.

```sh
cmake -S . -B build/go -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    -DABI_WERROR=ON -DABI_ARROW_GO=ON
cmake --build build/go
cargo run -p abi-coordinator -- \
    --worker go=./build/go/adapters/arrow_go/abi-worker-arrow-go \
    --worker-arg go=--consumer --worker-arg go=arrow-go-full \
    --cases corpus/a --out /tmp/go
```

## Results

All with go1.26.4, both consumers:

| Build | Versions | Date |
|---|---|---|
| Windows x86_64 | 18.7.0, 18.8.0, 18.9.0 | 2026-12-22 |
| Linux x86_64, gcc 13.3 | 18.7.0, 18.8.0, 18.9.0 | 2026-12-23 |
| the same with `ABI_SANITIZERS` | 18.9.0 | 2026-12-23 |

CI runs Corpus A on the last one.

**Corpus A**: every build ran 5650 of 5650 cells for every version. Every cell was accepted and nothing leaked. The logical digest matched on the
5640 cells that carry an array, unaligned buffers included; the other 10 are
schema-only streams. Every cell also carries the lifecycle violation
below, so the differential report counts all 5650 as disagreements;
`docs/expected-results.toml` allows that violation, and only alone. Neither ASan
nor UBSan reported anything, and LeakSanitizer found no leak at exit.

**Corpus B1**: one process per case. No version panicked, crashed or leaked on
Windows or on Linux without sanitizers. The table is Windows; Linux differs on
one case, and the sanitizers on two, given below it.

| Case | import, all three | `ValidateFull` 18.7.0 | 18.8.0 and 18.9.0 |
|---|---|---|---|
| `validity-absent-with-nulls` | refused | | |
| `data-buffer-null` | refused | | |
| `children-fewer-than-declared` | refused | | |
| `null-count-disagrees` | accepted | **accepted** | **refused** |
| `offsets-decreasing` | accepted | refused | refused |
| `dictionary-index-out-of-range` | accepted | refused | refused |
| `last-offset-beyond-values` | accepted | refused | refused |
| `data-buffer-too-small` | accepted | accepted | accepted |
| `offsets-buffer-empty` | accepted | accepted | accepted |
| `length-beyond-int32` | accepted | accepted | accepted |

The last four are `UNSPECIFIED`: no consumer can check a buffer's size.
Two of them depend on what lies past the buffer:

- `last-offset-beyond-values`: `ValidateFull` checks the bytes the offset reaches
  for UTF-8. Windows refused them, Linux accepted them, and ASan ends the process
  there with a heap-buffer-overflow, a 48-byte read. `arrow-go` accepts the case
  in every build.
- `offsets-buffer-empty`: the import takes the last offset from a buffer with no
  bytes. It accepted what it found on Windows and Linux; under ASan the offset is
  the allocator's fill pattern, -1094795586, and both consumers refuse it.

Of the three 18.8.0 changes issue #20 lists, this corpus shows one:
apache/arrow-go#993, the null count. 18.7.0 already refused the
`children-fewer-than-declared` and `dictionary-index-out-of-range` cases, so
#1046 and #1129 need other cases to be seen.

## Findings

### Arrow Go releases the children of an imported schema

**Status: confirmed on 18.7.0, 18.8.0, 18.9.0 and `main` at `b7f4701`; filed as
[apache/arrow-go#1948](https://github.com/apache/arrow-go/issues/1948) and fixed by
[#1949](https://github.com/apache/arrow-go/pull/1949), merged 2026-12-22 and in no
release yet.**

`importSchema` starts with `defer C.ArrowSchemaRelease(schema)` and calls itself
for every child and for the dictionary, so each is released through its own
callback before the parent is. The specification:

> Consumers MUST call a base structure's release callback when they won't be
> using it anymore, but they MUST not call any of its children's release
> callbacks (including the optional dictionary).
> (`format/CDataInterface.rst`, "Release callback semantics -- for consumers")

- **Reproduced without this project**: `findings/child_schema_release`, run by
  CTest as `arrow_go_finding_child_schema_release`. The test fails the day
  Arrow Go stops doing it.
- **Impact**: none seen. A producer whose parent callback skips children already
  marked released is unaffected, ours included. One whose children cannot be
  released on their own would be, and no such producer has been tested.
- **Schemas only.** No array case shows a child array released this way.
- **The fix** releases the base structure once and recurses without releasing.
  `main` with #1949 applied agrees on 5650 of 5650 cells, both consumers.
