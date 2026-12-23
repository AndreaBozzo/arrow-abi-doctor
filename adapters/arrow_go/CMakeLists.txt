# `go build` owns this target: cgo compiles glue.c and links the worker runtime.
# The Arrow Go version is the one go.mod pins. go-18.7.0.mod and go-18.8.0.mod
# pin the older releases a comparison needs, with their own checksums.
find_program(GO_EXECUTABLE go REQUIRED)

set(go_flags -trimpath)
set(go_cc "${CMAKE_C_COMPILER}")
set(go_sanitize "")
if(ABI_SANITIZERS)
  # The harness's C half is instrumented; Go code is not C, and -asan only adds
  # checks on the accesses it makes to C memory.
  list(APPEND go_flags -asan)
  set(go_sanitize "-fsanitize=address,undefined")
  # go build -asan takes gcc only when `--version` starts with "gcc", and CMake
  # finds it as `cc`. Ask for it by name, and insist it is the same compiler.
  if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
    find_program(ABI_GO_GCC gcc REQUIRED)
    execute_process(COMMAND "${ABI_GO_GCC}" -dumpfullversion
      OUTPUT_VARIABLE go_gcc_version OUTPUT_STRIP_TRAILING_WHITESPACE)
    if(NOT go_gcc_version VERSION_EQUAL CMAKE_C_COMPILER_VERSION)
      message(FATAL_ERROR "${ABI_GO_GCC} is ${go_gcc_version}, not the "
        "${CMAKE_C_COMPILER_VERSION} of ${CMAKE_C_COMPILER}; set ABI_GO_GCC")
    endif()
    set(go_cc "${ABI_GO_GCC}")
  endif()
endif()

function(add_arrow_go_worker target binary modfile)
  set(out "${CMAKE_CURRENT_BINARY_DIR}/${binary}${CMAKE_EXECUTABLE_SUFFIX}")
  string(REGEX REPLACE "mod$" "sum" sumfile ${modfile})
  # go build does not look inside an archive named in CGO_LDFLAGS: with only
  # the C runtime changed it calls the old executable up to date and keeps it.
  # Hence the dependency on the archives, and the removal before building.
  add_custom_command(OUTPUT "${out}"
    COMMAND ${CMAKE_COMMAND} -E rm -f "${out}"
    COMMAND ${CMAKE_COMMAND} -E env
      CGO_ENABLED=1
      "CC=${go_cc}"
      "CGO_CFLAGS=-O1 -g -I${PROJECT_SOURCE_DIR}/libabi/include -I${PROJECT_SOURCE_DIR}/adapters/common ${go_sanitize}"
      "CGO_LDFLAGS=$<TARGET_FILE:abi_worker> $<TARGET_FILE:abi> ${go_sanitize}"
      ${GO_EXECUTABLE} build ${go_flags} -modfile=${modfile} -o "${out}" .
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
    DEPENDS abi_worker abi $<TARGET_FILE:abi_worker> $<TARGET_FILE:abi>
      main.go glue.c glue.h ${modfile} ${sumfile}
      ${PROJECT_SOURCE_DIR}/adapters/common/worker.h
    VERBATIM)
  # Not named after the binary: with no .exe suffix, Ninja would have two rules
  # for one path.
  add_custom_target(${target} ${ARGN} DEPENDS "${out}")
endfunction()

add_arrow_go_worker(arrow-go-18.9.0 abi-worker-arrow-go go.mod ALL)
# The older two are built on request, so that CI fetches one version.
add_arrow_go_worker(arrow-go-18.8.0 abi-worker-arrow-go-18.8.0 go-18.8.0.mod)
add_arrow_go_worker(arrow-go-18.7.0 abi-worker-arrow-go-18.7.0 go-18.7.0.mod)

# The finding, reproduced without this project (README.md). It exits 0 while
# Arrow Go still releases children, so the test fails the day that is fixed.
add_test(NAME arrow_go_finding_child_schema_release
  COMMAND ${CMAKE_COMMAND} -E env CGO_ENABLED=1 "CC=${CMAKE_C_COMPILER}"
    ${GO_EXECUTABLE} run ./findings/child_schema_release
  WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR})
