/* A zero-length Arrow array whose values buffer is one byte off alignment. */
#include <duckdb.h>
#include <stdint.h>
#include <stdio.h>

struct ArrowSchema {
  const char          *format, *name, *metadata;
  int64_t              flags, n_children;
  struct ArrowSchema **children, *dictionary;
  void (*release)(struct ArrowSchema *);
  void *private_data;
};
struct ArrowArray {
  int64_t             length, null_count, offset, n_buffers, n_children;
  const void        **buffers;
  struct ArrowArray **children, *dictionary;
  void (*release)(struct ArrowArray *);
  void *private_data;
};
static void release_schema(struct ArrowSchema *s) { s->release = NULL; }
static void release_array(struct ArrowArray *a) { a->release = NULL; }

int main(int argc, char **argv) {
  static int32_t values[2]; /* argument "aligned" leaves the buffer aligned */
  const void    *col_buffers[2] = {NULL, (char *)values + (argc > 1 ? 0 : 1)};
  const void    *root_buffers[1] = {NULL};
  struct ArrowSchema col_s = {
      .format = "i", .name = "x", .flags = 2, .release = release_schema};
  struct ArrowSchema *cols_s[1] = {&col_s};
  struct ArrowSchema  root_s = {.format = "+s",
                                .name = "",
                                .n_children = 1,
                                .children = cols_s,
                                .release = release_schema};
  struct ArrowArray   col = {
        .n_buffers = 2, .buffers = col_buffers, .release = release_array};
  struct ArrowArray            *cols[1] = {&col};
  struct ArrowArray             root = {.n_buffers = 1,
                                        .buffers = root_buffers,
                                        .n_children = 1,
                                        .children = cols,
                                        .release = release_array};
  duckdb_database               db;
  duckdb_connection             con;
  duckdb_arrow_converted_schema schema = NULL;
  duckdb_data_chunk             chunk = NULL;
  duckdb_error_data             err;

  if (duckdb_open(NULL, &db) || duckdb_connect(db, &con)) return 1;
  err = duckdb_schema_from_arrow(con, &root_s, &schema);
  if (duckdb_error_data_has_error(err))
    return puts(duckdb_error_data_message(err)), 1;
  err = duckdb_data_chunk_from_arrow(con, &root, schema, &chunk);
  if (duckdb_error_data_has_error(err))
    return puts(duckdb_error_data_message(err)), 1;
  printf("%s: imported %d rows\n", duckdb_library_version(),
         (int)duckdb_data_chunk_get_size(chunk));
  return 0;
}
