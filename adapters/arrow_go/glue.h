/*
 * The C half of the Arrow Go worker: the AbiConsumer table, whose callbacks
 * are Go functions.
 */
#ifndef ABI_ARROW_GO_GLUE_H
#define ABI_ARROW_GO_GLUE_H

#include "worker.h"

/* Runs one case with `handle` (a cgo.Handle) as the consumer's context. */
void abi_go_run_case(AbiWorker *w, const char *case_path, uintptr_t handle);

#endif /* ABI_ARROW_GO_GLUE_H */
