// Arrow Go behind the worker protocol: a C Data and C Stream importer that
// shares no code with Arrow C++, arrow-rs, nanoarrow or DuckDB.
//
//   - a schema and an array: cdata.ImportCArrowSchema, then
//     cdata.ImportCRecordBatchWithSchema. Those are the two halves of
//     cdata.ImportCRecordBatch, called apart because a call sequence can put
//     something between them.
//   - a stream: cdata.ImportCRecordReader, which asks the stream for its schema
//     at once; each STREAM_GET_NEXT is one Read.
//
// An import does not validate: array.ValidateFull is a call the user makes. So
// this worker fronts two consumers. "arrow-go" imports and re-exports, and
// "arrow-go-full" calls ValidateFull on every column in between. A case only
// the second refuses is one Arrow Go catches only when asked.
//
// A Go panic is recovered at the callback and reported as `panicked`. A fault
// on a bad C pointer is fatal in Go and ends the process, as it would end any
// program that did the import; debug.SetPanicOnFault would hide that, so it is
// not set.
package main

/*
#cgo CFLAGS: -std=gnu11
#include <stdlib.h>
#include "glue.h"
*/
import "C"

import (
	"errors"
	"fmt"
	"io"
	"os"
	"runtime"
	"runtime/cgo"
	"runtime/debug"
	"unsafe"

	"github.com/apache/arrow-go/v18/arrow"
	"github.com/apache/arrow-go/v18/arrow/array"
	"github.com/apache/arrow-go/v18/arrow/arrio"
	"github.com/apache/arrow-go/v18/arrow/cdata"
)

const arrowModule = "github.com/apache/arrow-go/v18"

// consumer is what Arrow Go holds during one case.
type consumer struct {
	full    bool
	worker  *C.AbiWorker
	digest  *C.AbiWorkerDigest
	schema  *arrow.Schema
	batch   arrow.RecordBatch
	reader  arrio.Reader
	batches int
}

func of(h C.uintptr_t) *consumer {
	return cgo.Handle(h).Value().(*consumer)
}

// setReason copies s into one of the runtime's fixed-size reason buffers.
func setReason(dst *C.char, n C.size_t, s string) {
	buf := unsafe.Slice((*byte)(unsafe.Pointer(dst)), int(n))
	buf[copy(buf[:len(buf)-1], s)] = 0
}

// guard runs one callback, turning an error into a refusal and a panic into a
// refusal marked as one.
func (c *consumer) guard(why *C.char, n C.size_t, f func() error) (refused C.int) {
	defer func() {
		if p := recover(); p != nil {
			c.worker.panicked = 1
			setReason(why, n, fmt.Sprintf("panic: %v", p))
			refused = 1
		}
	}()
	if err := f(); err != nil {
		setReason(why, n, err.Error())
		return 1
	}
	return 0
}

// take validates, if this consumer does, then exports the batch and digests
// what came back.
func (c *consumer) take(batch arrow.RecordBatch) error {
	if c.full {
		for i, col := range batch.Columns() {
			if err := array.ValidateFull(col); err != nil {
				return fmt.Errorf("ValidateFull: column %d: %w", i, err)
			}
		}
	}
	// C memory, zeroed: what the export functions require of their targets.
	s := (*C.struct_ArrowSchema)(C.calloc(1, C.sizeof_struct_ArrowSchema))
	a := (*C.struct_ArrowArray)(C.calloc(1, C.sizeof_struct_ArrowArray))
	cs, ca := (*cdata.CArrowSchema)(unsafe.Pointer(s)), (*cdata.CArrowArray)(unsafe.Pointer(a))
	defer func() {
		cdata.ReleaseCArrowArray(ca)
		cdata.ReleaseCArrowSchema(cs)
		C.free(unsafe.Pointer(a))
		C.free(unsafe.Pointer(s))
	}()
	cdata.ExportArrowRecordBatch(batch, ca, cs)
	C.abi_worker_digest_received(c.digest, s, a)
	return nil
}

func (c *consumer) dropBatch() {
	if c.batch != nil {
		c.batch.Release()
		c.batch = nil
	}
}

//export goBegin
func goBegin(h C.uintptr_t, w *C.AbiWorker, d *C.AbiWorkerDigest) {
	c := of(h)
	c.worker, c.digest = w, d
}

//export goImportSchema
func goImportSchema(h C.uintptr_t, s *C.struct_ArrowSchema, why *C.char, n C.size_t) C.int {
	c := of(h)
	return c.guard(why, n, func() (err error) {
		c.schema, err = cdata.ImportCArrowSchema((*cdata.CArrowSchema)(unsafe.Pointer(s)))
		if err != nil {
			return fmt.Errorf("ImportCArrowSchema: %w", err)
		}
		return nil
	})
}

//export goImportArray
func goImportArray(h C.uintptr_t, a *C.struct_ArrowArray, why *C.char, n C.size_t) C.int {
	c := of(h)
	return c.guard(why, n, func() error {
		if c.schema == nil {
			return errors.New("no schema was imported before the array")
		}
		batch, err := cdata.ImportCRecordBatchWithSchema(
			(*cdata.CArrowArray)(unsafe.Pointer(a)), c.schema)
		if err != nil {
			return fmt.Errorf("ImportCRecordBatchWithSchema: %w", err)
		}
		c.batch = batch
		return c.take(batch)
	})
}

//export goImportStream
func goImportStream(h C.uintptr_t, s *C.struct_ArrowArrayStream, why *C.char, n C.size_t) C.int {
	c := of(h)
	return c.guard(why, n, func() error {
		reader, err := cdata.ImportCRecordReader((*cdata.CArrowArrayStream)(unsafe.Pointer(s)), nil)
		if err != nil {
			return fmt.Errorf("ImportCRecordReader: %w", err)
		}
		c.reader = reader
		return nil
	})
}

//export goStreamGetSchema
func goStreamGetSchema(h C.uintptr_t, why *C.char, n C.size_t) C.int {
	c := of(h)
	return c.guard(why, n, func() error {
		r, ok := c.reader.(interface{ Schema() *arrow.Schema })
		if !ok || r.Schema() == nil {
			return errors.New("the reader has no schema")
		}
		return nil
	})
}

//export goStreamGetNext
func goStreamGetNext(h C.uintptr_t, eof *C.int, why *C.char, n C.size_t) C.int {
	c := of(h)
	return c.guard(why, n, func() error {
		c.dropBatch()
		batch, err := c.reader.Read()
		*eof = 0
		if errors.Is(err, io.EOF) {
			*eof = 1
			return nil
		}
		if err != nil {
			return fmt.Errorf("Read: %w", err)
		}
		// The reader keeps its own reference until the next Read; this one is
		// ours, dropped by dropBatch.
		batch.Retain()
		c.batch = batch
		c.batches++
		// One batch is all the model's streams hold; a second is not digested.
		if c.batches > 1 {
			c.digest.have_received = 0
			setReason(&c.digest.received_error[0], C.ABI_WORKER_REASON_SIZE,
				"the stream delivered more than one batch")
			return nil
		}
		return c.take(batch)
	})
}

//export goReleaseBase
func goReleaseBase(h C.uintptr_t) { of(h).release() }

func (c *consumer) release() {
	c.dropBatch()
	if r, ok := c.reader.(interface{ Release() }); ok {
		r.Release()
	}
	c.reader, c.schema = nil, nil
}

// version is the module actually linked, with the toolchain that built it.
func version() string {
	if info, ok := debug.ReadBuildInfo(); ok {
		for _, dep := range info.Deps {
			if dep.Path == arrowModule {
				return fmt.Sprintf("%s (%s)", dep.Version, runtime.Version())
			}
		}
	}
	return fmt.Sprintf("unknown (%s)", runtime.Version())
}

func run() int {
	// Freed at the end, though the process is about to exit: LeakSanitizer looks
	// then, and has to find nothing for a leak of Arrow Go's to stand out.
	var owned []unsafe.Pointer
	defer func() {
		for _, p := range owned {
			C.free(p)
		}
	}()
	cstring := func(s string) *C.char {
		p := C.CString(s)
		owned = append(owned, unsafe.Pointer(p))
		return p
	}
	argv := make([]*C.char, len(os.Args))
	for i, arg := range os.Args {
		argv[i] = cstring(arg)
	}
	cargv := (**C.char)(C.calloc(C.size_t(len(argv)+1), C.size_t(unsafe.Sizeof(argv[0]))))
	owned = append(owned, unsafe.Pointer(cargv))
	copy(unsafe.Slice(cargv, len(argv)), argv)

	var args C.AbiWorkerArgs
	if C.abi_worker_parse_args(C.int(len(argv)), cargv, &args) != 0 {
		return 1
	}
	name := "arrow-go"
	if args.consumer != nil {
		name = C.GoString(args.consumer)
	}
	if name != "arrow-go" && name != "arrow-go-full" {
		fmt.Fprintf(os.Stderr, "error: unknown consumer %q: arrow-go or arrow-go-full\n", name)
		return 1
	}

	// Both outlive every call into C and are read by it, so they are C's.
	list := (*C.AbiCaseList)(C.calloc(1, C.sizeof_AbiCaseList))
	w := (*C.AbiWorker)(C.calloc(1, C.sizeof_AbiWorker))
	owned = append(owned, unsafe.Pointer(list), unsafe.Pointer(w))
	if C.abi_worker_read_cases(args.cases, list) != 0 {
		return 1
	}
	if C.abi_worker_open(&args, w) != 0 {
		return 1
	}
	// Arrow Go moves what it takes into storage of its own.
	w.consumer_moves = 1
	w.hands_back = 1
	C.abi_worker_header(w, cstring(name), cstring(version()))

	for _, path := range unsafe.Slice(list.paths, int(list.count)) {
		c := &consumer{full: name == "arrow-go-full"}
		h := cgo.NewHandle(c)
		C.abi_go_run_case(w, path, C.uintptr_t(h))
		// RELEASE_BASE never runs for a case refused at its first import.
		c.release()
		h.Delete()
	}
	C.abi_worker_close(w)
	C.abi_case_list_free(list)
	return 0
}

func main() { os.Exit(run()) }
