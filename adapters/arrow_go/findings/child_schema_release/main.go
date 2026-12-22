// Arrow Go releases the children of an imported ArrowSchema itself.
//
// The C Data Interface: "Consumers MUST call a base structure's release
// callback when they won't be using it anymore, but they MUST not call any of
// its children's release callbacks (including the optional dictionary)."
//
// The producer below is a struct of one dictionary-encoded int32. Its parent
// callback walks the tree, as the specification asks, and every callback notes
// whether it was entered from that walk or from outside. Nothing here depends
// on arrow-abi-doctor.
//
// Exit 0: a child or dictionary was released from outside. Exit 1: none was.
package main

/*
#include <stdint.h>
#include <stdio.h>
#include <string.h>

struct ArrowSchema {
  const char *format;
  const char *name;
  const char *metadata;
  int64_t flags;
  int64_t n_children;
  struct ArrowSchema **children;
  struct ArrowSchema *dictionary;
  void (*release)(struct ArrowSchema *);
  void *private_data;
};

static int walking, from_outside;

static void release(struct ArrowSchema *s) {
  const char *who = (const char *)s->private_data;
  int64_t i;
  printf("%s released %s\n", who, walking ? "by its parent" : "by the consumer");
  if (!walking && strcmp(who, "root") != 0) from_outside++;
  walking++;
  for (i = 0; i < s->n_children; i++)
    if (s->children[i]->release) s->children[i]->release(s->children[i]);
  if (s->dictionary && s->dictionary->release)
    s->dictionary->release(s->dictionary);
  walking--;
  s->release = NULL;
}

static struct ArrowSchema root, child, dict;
static struct ArrowSchema *children[1];

static struct ArrowSchema *make(void) {
  dict = (struct ArrowSchema){"u", "", NULL, 2, 0, NULL, NULL, release, "dictionary"};
  child = (struct ArrowSchema){"i", "f0", NULL, 2, 0, NULL, &dict, release, "child"};
  children[0] = &child;
  root = (struct ArrowSchema){"+s", "", NULL, 0, 1, children, NULL, release, "root"};
  return &root;
}

static int count(void) { fflush(stdout); return from_outside; }
*/
import "C"

import (
	"fmt"
	"os"
	"unsafe"

	"github.com/apache/arrow-go/v18/arrow/cdata"
)

func main() {
	schema, err := cdata.ImportCArrowSchema((*cdata.CArrowSchema)(unsafe.Pointer(C.make())))
	n := int(C.count())
	if err != nil {
		fmt.Println("import failed:", err)
		os.Exit(2)
	}
	fmt.Printf("imported %v\n%d release(s) the consumer must not make\n", schema.Field(0).Type, n)
	if n == 0 {
		os.Exit(1)
	}
}
