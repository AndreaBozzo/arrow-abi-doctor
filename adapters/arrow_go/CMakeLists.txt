# `go build` owns this target: cgo compiles glue.c and links the worker runtime.
# The Arrow Go version is the one go.mod pins. go-18.7.0.mod and go-18.8.0.mod
# pin the older releases a comparison needs, with their own checksums.
find_program(GO_EXECUTABLE go REQUIRED)

set(go_flags -trimpath)
set(go_ldflags "")
if(ABI_SANITIZERS)
  # The harness's C half is instrumented; Go code is not C, and -asan only adds
  # checks on the accesses it makes to C memory.
  list(APPEND go_flags -asan)
  set(go_ldflags "-fsanitize=address,undefined")
endif()

function(add_arrow_go_worker target modfile)
  set(out "${CMAKE_CURRENT_BINARY_DIR}/${target}${CMAKE_EXECUTABLE_SUFFIX}")
  string(REGEX REPLACE "mod$" "sum" sumfile ${modfile})
  # go build does not look inside an archive named in CGO_LDFLAGS: with only
  # the C runtime changed it calls the old executable up to date and keeps it.
  # Hence the dependency on the archives, and the removal before building.
  add_custom_command(OUTPUT "${out}"
    COMMAND ${CMAKE_COMMAND} -E rm -f "${out}"
    COMMAND ${CMAKE_COMMAND} -E env
      CGO_ENABLED=1
      "CC=${CMAKE_C_COMPILER}"
      "CGO_CFLAGS=-O1 -g -I${PROJECT_SOURCE_DIR}/libabi/include -I${PROJECT_SOURCE_DIR}/adapters/common"
      "CGO_LDFLAGS=$<TARGET_FILE:abi_worker> $<TARGET_FILE:abi> ${go_ldflags}"
      ${GO_EXECUTABLE} build ${go_flags} -modfile=${modfile} -o "${out}" .
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
    DEPENDS abi_worker abi $<TARGET_FILE:abi_worker> $<TARGET_FILE:abi>
      main.go glue.c glue.h ${modfile} ${sumfile}
      ${PROJECT_SOURCE_DIR}/adapters/common/worker.h
    VERBATIM)
  add_custom_target(${target} ALL DEPENDS "${out}")
endfunction()

add_arrow_go_worker(abi-worker-arrow-go go.mod)
add_arrow_go_worker(abi-worker-arrow-go-18.8.0 go-18.8.0.mod)
add_arrow_go_worker(abi-worker-arrow-go-18.7.0 go-18.7.0.mod)

# The finding, reproduced without this project (README.md). It exits 0 while
# Arrow Go still releases children, so the test fails the day that is fixed.
add_test(NAME arrow_go_finding_child_schema_release
  COMMAND ${CMAKE_COMMAND} -E env CGO_ENABLED=1 "CC=${CMAKE_C_COMPILER}"
    ${GO_EXECUTABLE} run ./findings/child_schema_release
  WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR})
