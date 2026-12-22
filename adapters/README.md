# adapters — per-engine consumers

Each adapter sits behind one stable C interface, so adding an engine does not
touch the core and new engines can arrive as outside contributions. Every
adapter speaks [docs/worker-protocol.md](../docs/worker-protocol.md) and runs in
its own process, supervised by `coordinator/`; the dataprof smoke harness is the
one thing here that still runs standalone.

| Adapter | Milestone | Language |
|---|---|---|
| `null`      | M1 — the minimal conforming consumer, and the control voice | C |
| `faulty`    | M1 — a test instrument, not a consumer | C |
| `dataprof`  | M0.5 — smoke test of our own instrument; M1 — the Python worker, pyarrow and dataprof as the first differential pair | C + Python |
| `arrow_cpp` | M1 — Arrow C++ built from pinned source, under the sanitizers | C++ |
| `duckdb`    | M1 — DuckDB built from pinned source, under the sanitizers | C, over DuckDB's C API |
| `arrow_go`  | M3 — Arrow Go's `cdata`, with and without `ValidateFull` ([README](arrow_go/README.md)) | Go + C |
| `arrow_rs`  | M3 | Rust |
| `adbc`      | M3 | C |

`common/` holds the worker runtime the C-family adapters share: argument
parsing, the case list, and the result stream — including the per-case flush
that makes a crash attributable to a case.

`null/` imports a reconstruction and immediately releases it, which is all the
interface asks of a consumer. That makes it the control voice of a differential
run: a case the null consumer cannot survive is a defect on *our* side, because
there is no consumer logic left for it to be in. It reads no buffer and compares
no value, so a silent divergence is invisible to it by construction.

`faulty/` crashes, hangs, exits non-zero or truncates its stream on demand
(`ABI_FAULTY_MODE`, `ABI_FAULTY_AT`). It is never a voice in a differential run;
it exists so the coordinator's abnormal-termination paths are exercised by a
process that really does those things rather than by a test double. Its
`drop-offset` mode fails the other way, by answering wrongly: it hands back the
case with every offset zeroed, which is how `check_digest_divergence.py` shows
the logical digest catching a silent divergence that really happened.

`dataprof/` holds a CPython extension that presents a reconstructed case as an
Arrow PyCapsule producer, plus the smoke harness. Going in through the
PyCapsule interface means the consumer's real production import path is
exercised rather than a bespoke test hook — see `docs/m0.5-smoke.md`. The smoke
harness predates the worker protocol and still runs standalone.

`dataprof/abi_worker.py` is the same extension behind the worker protocol, one
consumer per process: `--consumer pyarrow` (Arrow C++'s `ImportArray`) or
`--consumer dataprof` (arrow-rs `from_ffi`). That is an Arrow C++ against
arrow-rs pair, each through its production import path, and the first
differential pair the coordinator runs (issue #17). pyarrow re-exports what it
imported, so its lines carry a `received` digest. Neither wheel is
sanitizer-instrumented; `arrow_cpp/` is the instrumented Arrow C++.

`arrow_cpp/` is Arrow C++ behind the worker protocol, built from the pinned
Apache source release with ASan and UBSan (issue #11). It calls the same import
functions pyarrow does (`ImportSchema`, `ImportRecordBatch`,
`ImportRecordBatchReader`) and re-exports every batch for a `received` digest,
so it and pyarrow differ in instrumentation only. `arrow_cpp/README.md` has the
provenance.

`duckdb/` is DuckDB behind the worker protocol, built from its pinned source
tree with DuckDB itself instrumented (issue #12). A schema and an array go in
through `duckdb_schema_from_arrow` and `duckdb_data_chunk_from_arrow`. The chunk
DuckDB built comes back out through `duckdb_data_chunk_to_arrow`, so its lines
carry a `received` digest. Streams are not taken: the current C API has no
stream import, and the deprecated one leaks. `duckdb/README.md` has the
provenance and two findings.

```sh
cargo run -p abi-coordinator -- \
    --worker pyarrow=python --worker-arg pyarrow=adapters/dataprof/abi_worker.py \
    --worker-arg pyarrow=--consumer --worker-arg pyarrow=pyarrow \
    --worker dataprof=python --worker-arg dataprof=adapters/dataprof/abi_worker.py \
    --worker-arg dataprof=--consumer --worker-arg dataprof=dataprof \
    --cases corpus/a --out /tmp/pair
```
