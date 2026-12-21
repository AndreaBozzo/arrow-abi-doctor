# adapters/duckdb — DuckDB as a C Data Interface consumer

DuckDB's Arrow import is its own code, not a re-export of Arrow C++, which is
what makes it an independent voice in a differential run (issue #12).

## Provenance

| | |
|---|---|
| Version | DuckDB 2.0.1 |
| Source | the tag's source archive, `archive/refs/tags/v2.0.1.tar.gz` |
| SHA-256 | `1deae9d4917bd069c46c25c6ddbe51a2ef06cc7c12e6a10132af4fa0fb834a14` |
| Commit | `8d78114e90a53823803660bf821f6073ac87da8c` |

GitHub publishes no hash for a generated source archive, so the SHA-256 is the
one this project computed when pinning it. The archive's own embedded commit id
(`git get-tar-commit-id`) is the tag's commit as the GitHub API reports it,
which is what ties the hash to the release. CMake refuses an archive with any
other hash.

It is built by DuckDB's own CMake as an external project, not vendored, and
not from the release amalgamation. The amalgamation is one 25 MB translation
unit. Built plainly it took 13.5 minutes and 13.7 GB of compiler memory, and
under ASan it was still swapping on a 15 GB host after 31 minutes. The source
build took 20.5 minutes on 6 jobs, with about 3 GB per compiler.

```sh
cmake -S . -B build -G Ninja -DABI_DUCKDB=ON [-DABI_SANITIZERS=ON]
cmake --build build --target abi-worker-duckdb
```

DuckDB is built as RelWithDebInfo, with its assertions as released, and
without the parquet extension, the shell or its unit tests. Under
`ABI_SANITIZERS` there are two departures from the shipped build:

- DuckDB itself is instrumented with ASan and UBSan, except UBSan's
  `nonnull-attribute` check (see the zero-length finding below).
- jemalloc is off. DuckDB allocates its vectors through it, and ASan cannot
  see into an allocator it did not replace.

## What it exercises

| Case | DuckDB entry point | Ownership, per DuckDB's header |
|---|---|---|
| schema + array | `duckdb_schema_from_arrow`, `duckdb_data_chunk_from_arrow` | the schema stays the caller's; the array becomes the data chunk's |
| stream | not run | — |

The chunk DuckDB built is exported back with `duckdb_data_chunk_to_arrow`, so
every accepted line carries a `received` digest. DuckDB moves what it takes
into its own storage, so its releases are judged without the strict location
rule, as pyarrow's are.

**Streams are not run.** DuckDB's current C API has no stream import. The
deprecated one, `duckdb_arrow_scan`, never releases the schemas it asks the
stream for; see the finding below. Run through it, every stream cell of the
model would report that one known leak, and nothing else in those cells could
be seen. So DuckDB makes no claim over the stream lifecycles, as dataprof makes
none.

## Findings

### An unaligned buffer is kept, and read through a misaligned pointer

**Status: fixed in DuckDB 2.0.0
([duckdb/duckdb#27147](https://github.com/duckdb/duckdb/pull/27147)), checked
here on 2.0.1: every array cell of Corpus A agrees with UBSan's alignment check
on (2026-12-21, CI run 50870346982). The fix added the zero-length finding
below.** Reproduced on 1.5.5 and on 1.5.6 (2026-09-28),
each built from the pinned source, and on DuckDB's development branch
(`v2.0-cyanoptera` at `795e1c1`, a Debug build, which has UBSan on by
default). Filed as
[duckdb/duckdb#26076](https://github.com/duckdb/duckdb/issues/26076) on
2026-09-23, with a compact C-API reproducer.

Two sites, the same on both builds. One unaligned case per type, alignment and
offset in Corpus A, each run in its own process:

| Buffer | Misaligned by | UBSan |
|---|---|---|
| `utf8` offsets | +1 | `SetVectorString<uint32_t>`, **during the import** |
| `int32` values | +1 | `ArrowScalarBaseData<int>::Append`, on the zero-copied vector |
| `int64`, `double` values | +1, +4 | `ArrowScalarBaseData<…>::Append`, likewise |
| `int32` values, `utf8` offsets | +4 | none: aligned for 4 bytes |
| `bool` | any | none |

The C Data Interface lets a consumer decline unaligned memory, provided it
documents that ("Consumers MAY decide not to support unaligned memory").
DuckDB does not decline it. `duckdb_data_chunk_from_arrow` makes the caller's
values buffer the data of its own vector, with no copy, at the same unaligned
address. DuckDB's typed reads through that vector are then loads of a
misaligned `int32_t`, which is undefined behaviour in C++. Corpus A found it
on its first unaligned cell (`int32`, length one, offset 1, alignment +1).

`findings/unaligned_int32.c` (retired with the fix; see this file's git history) reproduced it with
DuckDB's C API and nothing of this project: four `int32` values one byte past
a 4-byte boundary, imported, then exported with `duckdb_data_chunk_to_arrow`.
Against DuckDB built with UBSan's alignment check on:

```
src/include/duckdb/common/arrow/appender/scalar_data.hpp:116:62: runtime error:
  load of misaligned address 0x5c750dfaac21 for type 'const int', which requires 4 byte alignment
    #0 in duckdb::ArrowScalarBaseData<int, int, duckdb::ArrowScalarConverter>::Append(...)
    #1 in duckdb::ArrowAppendData::AppendChild(...) src/common/arrow/appender/append_data.cpp:39
    #2 in duckdb::ArrowAppender::Append(...) src/common/arrow/arrow_appender.cpp:41
    #3 in duckdb::ArrowConverter::ToArrowArray(...) src/common/arrow/arrow_converter.cpp:23
    #4 in duckdb_data_chunk_to_arrow src/main/capi/arrow-c.cpp:60
```

On x86-64 the load happens to work and the values come back intact. That is
the hardware tolerating it, not the code being correct. On a platform that
traps on misaligned loads, or under a compiler that exploits the UB, it need
not work.

Until 2.0.1, DuckDB was built here with `-fno-sanitize=alignment`, carved out
by name as refval carves out nanoarrow's (#945), and the ctest
`duckdb_finding_unaligned_int32` checked on every sanitizer run that DuckDB's
vector data *was* the caller's unaligned buffer. On 2.0.1 that test failed as
designed: the vector data is a separate, aligned copy and the values read back
intact, so the reproducer was retired.

The 2.0.1 worker still crashed, on a zero-length case, and the alignment
carve-out was put back for it by mistake. The crash is the next finding and has
nothing to do with alignment checking: it happens with the check on and off.

### A zero-length unaligned array reaches `memcpy` with a null destination

**Status: open on 2.0.1 and on DuckDB's `main` (source read 2026-12-21).
Reported on 2026-12-21 as a
[comment on duckdb/duckdb#26076](https://github.com/duckdb/duckdb/issues/26076#issuecomment-7922633841).** Case `03d0552725c149a56bbf60532e5d8303`: `int32`, length zero, offset
9, one byte past alignment, validity omitted. From CI run 50862746466:

```
src/function/table/arrow_conversion.cpp:96:8: runtime error:
  null pointer passed as argument 1, which is declared to never be null
    #0 in SetVectorData arrow_conversion.cpp:96
    #1 in duckdb::ArrowToDuckDBConversion::ColumnArrowToDuckDB(...)
    #2 in duckdb_data_chunk_from_arrow src/main/capi/v1/arrow-c.cpp:196
```

`SetVectorData`, added with the fix for #26076, copies an unaligned buffer into
the vector's own memory. For an array of length zero that memory is null, and
the call is `memcpy(nullptr, data, 0)`. It copies nothing and gives no wrong
value. It is undefined behaviour in C before C2y and in C++, and it aborts a UBSan
build. Returning before the copy when `size` is 0 would avoid it.

[`findings/zero_length_unaligned.c`](findings/zero_length_unaligned.c)
reproduces it with DuckDB's C API and nothing of this project. With
`arrow_conversion.cpp` built under UBSan and linked into the 2.0.1 static
library, it aborts at line 96. With the buffer aligned (any argument), or with a
`size > 0` guard around the copy, it imports 0 rows. It is not a ctest: the
build here turns off the check that reports it.

DuckDB is built here with `-fno-sanitize=nonnull-attribute` for this, so that the
cells after it run.

### `duckdb_arrow_scan` leaks every schema it asks for — known upstream

**Status: known and not fixed. Not filed from here.** duckdb/duckdb#16050
proposed the fix and was closed unmerged on 2025-10-01, because the API is
deprecated in favour of the new Arrow C API (duckdb/duckdb#18246).

`duckdb_arrow_scan` calls the stream's `get_schema`, and so does the view's
bind (`FactoryGetSchema`). Each time, it sets the returned root `release` to
NULL and never calls it. Under the C Stream Interface, the caller of
`get_schema` owns the result and must release it.

[`findings/arrow_scan_schema_leak.c`](findings/arrow_scan_schema_leak.c)
reproduces it with DuckDB's C API and nothing of this project. Against 1.5.6
built from the pinned source, with sanitizers:

```
sum(x) = 6
DuckDB v1.5.6: get_schema() called 5 time(s), 0 schema(s) released
```

LeakSanitizer attributes the leaked schemas to `duckdb_arrow_scan`
(`src/main/capi/arrow-c.cpp:448`) and to `FactoryGetSchema` (`:359`) under
`ArrowScanBind`. The query answer is right; only ownership is wrong.

The ctest `duckdb_finding_arrow_scan_schema_leak` requires the leak, so it fails
when a pinned DuckDB stops leaking or drops the API. At that point, this
section and the worker's stream decision need revisiting.
