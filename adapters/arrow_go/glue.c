#include <string.h>

#include "_cgo_export.h"

/* The context travels as an integer handle: C may not keep a Go pointer. */
typedef struct {
  uintptr_t handle;
} Ctx;

static uintptr_t handle_of(void *ctx) { return ((Ctx *)ctx)->handle; }

static int import_schema(void *ctx, struct ArrowSchema *s, char *why,
                         size_t n) {
  return goImportSchema(handle_of(ctx), s, why, n);
}

static int import_array(void *ctx, struct ArrowArray *a, char *why, size_t n) {
  return goImportArray(handle_of(ctx), a, why, n);
}

static int import_stream(void *ctx, struct ArrowArrayStream *s, char *why,
                         size_t n) {
  return goImportStream(handle_of(ctx), s, why, n);
}

static int stream_get_schema(void *ctx, char *why, size_t n) {
  return goStreamGetSchema(handle_of(ctx), why, n);
}

static int stream_get_next(void *ctx, int *eof, char *why, size_t n) {
  return goStreamGetNext(handle_of(ctx), eof, why, n);
}

static void release_base(void *ctx) { goReleaseBase(handle_of(ctx)); }

void abi_go_run_case(AbiWorker *w, const char *case_path, uintptr_t handle) {
  AbiConsumer     consumer;
  AbiWorkerDigest dg;
  Ctx             ctx;

  memset(&consumer, 0, sizeof(consumer));
  memset(&dg, 0, sizeof(dg));
  ctx.handle = handle;
  goBegin(handle, w, &dg);
  consumer.ctx = &ctx;
  consumer.import_schema = import_schema;
  consumer.import_array = import_array;
  consumer.release_base = release_base;
  consumer.import_stream = import_stream;
  consumer.stream_get_schema = stream_get_schema;
  consumer.stream_get_next = stream_get_next;
  abi_worker_run_case(w, case_path, &consumer, &dg);
}
