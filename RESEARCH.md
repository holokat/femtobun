# Existing-language performance assessment

## Conclusion

No programming language is the universal speed, memory, code-size, latency, and energy winner. The result depends on the program, algorithm, compiler, flags, runtime, libraries, target, input, and measurement method. The Computer Language Benchmarks Game makes the same scope warning about its toy programs and crowd-sourced tuning: [scope](https://benchmarksgame-team.pages.debian.net/benchmarksgame/why-measure-toy-benchmark-programs.html) and [method](https://benchmarksgame-team.pages.debian.net/benchmarksgame/how-programs-are-measured.html).

C is the required reference baseline for this project. It can express the needed native kernel with no required collector, interpreter, scheduler, or allocator. Its compilers and ABI support are mature, and freestanding implementations can omit most hosted runtime assumptions. GCC documents hosted and freestanding C explicitly in its [language standards guide](https://gcc.gnu.org/onlinedocs/gcc/Standards.html).

Assembly remains the lower-level oracle for a specific processor and kernel. It is target-specific, costly to maintain, and a weak whole-language comparison. Intel's optimization guidance states that target-aware compilers can often match or beat hand coding, with intrinsics or assembly reserved for measured compiler misses: [Intel optimization manual](https://cdrdv2-public.intel.com/814198/248966-Optimization-Reference-Manual-V1-049.pdf).

## C primitives and execution model

C exposes a small set of mechanisms that map well to native machines:

- fixed and implementation-defined scalar integer and floating types;
- pointers, arrays, address arithmetic, and explicit object lifetimes;
- structures and unions with ordered members plus ABI-specific padding and alignment;
- functions, branches, loops, translation units, and external symbols;
- automatic, static, and dynamically allocated storage selected by the program;
- a preprocessor and compile-time constants.

A conventional C build parses source, checks and lowers it into compiler IR, optimizes that IR, selects target instructions, writes object files, and links them into an executable or library. C needs no virtual machine or garbage collector. A small kernel can use caller-owned memory and perform zero allocation.

C's performance ceiling comes with sharp edges. Undefined behavior, aliasing assumptions, unchecked bounds, manual lifetime control, and implementation-defined details can make an invalid program appear fast. Correctness builds, sanitizers, exact unsigned arithmetic, output consumption, and optimized-code inspection are necessary controls. Clang documents undefined-behavior and optimization behavior in its [user manual](https://clang.llvm.org/docs/UsersManual.html).

## Other serious candidates

| Candidate | Strengths | Resource tradeoffs | Role here |
|---|---|---|---|
| C++ | Native AOT, templates, constexpr computation, allocators, SIMD, RAII | Exceptions, templates, libraries, and specialization can add code and metadata | Expert ceiling for abstraction-heavy workloads |
| Rust | Native AOT, ownership without pervasive GC, optional allocation, `no_std`, configurable panic and LTO | Bounds checks, monomorphization, panic strategy, and library choices affect size | Safety-preserving systems baseline |
| Zig | Explicit allocators, freestanding targets, compile-time specialization, separate speed and size modes | Fast and small modes can disable safety checks; compiler versions matter | Strong future baseline when installed |
| Ada/SPARK | Native code, range checks, analyzable runtime-error obligations, stack tooling, deterministic profiles | Full runtimes and checks may cost space or time | Predictability and assurance baseline |
| Assembly | Exact ISA and calling-sequence control | Target-specific, expensive, fragile across revisions | Hot-kernel oracle only |
| Domain-specific systems | Halide, ISPC, CUDA, and similar systems expose schedule, vector, and hardware intent | Wins transfer only to matching domains and hardware | Separate domain-peak track |

Rust's `no_std` mode and ownership model are documented in the [Rust Reference](https://doc.rust-lang.org/reference/names/preludes.html#the-no_std-attribute) and [Rustonomicon](https://doc.rust-lang.org/stable/nomicon/ownership.html). Rust compiler size and optimization controls are listed in the [rustc code generation options](https://doc.rust-lang.org/stable/rustc/codegen-options/).

Zig documents explicit allocation, freestanding compilation, and the absence of hidden control flow in its [language overview](https://ziglang.org/learn/overview/). AdaCore documents deterministic tasking profiles and runtimes in its [Ravenscar profile guide](https://docs.adacore.com/gnat_ugx-docs/html/gnat_ugx/gnat_ugx/the_predefined_profiles.html) and [runtime guide](https://docs.adacore.com/gnat_ugx-docs/html/gnat_ugx/gnat_ugx/gnat_runtimes.html). SPARK can establish absence of runtime errors for analyzed code only when its obligations succeed and boundary assumptions hold, as described in the [SPARK usage guide](https://docs.adacore.com/spark2014-docs/html/ug/en/usage_scenarios.html). GNATstack bounds depend on complete call information and bounded frames, as its [tool guide](https://docs.adacore.com/live/wave/gnatstack/html/gnatstack_ug/The_GNATstack_Tool.html) explains.

Halide demonstrates a useful language-design lesson for Femtobun: preserve algorithmic intent separately from an execution schedule. The programmer can specify a schedule and the compiler realizes it; an autoscheduler is a separate mechanism. See the [Halide paper](https://people.csail.mit.edu/jrk/halide12/).

## What “resource-efficient” must measure

One score would hide incompatible objectives. A defensible comparison reports a Pareto frontier across:

- steady-state kernel time and throughput;
- startup and cold-completion time;
- median and tail latency;
- peak RSS and language-managed allocation;
- stack high-water mark and allocation count;
- executable bytes, text, read-only data, writable data, and BSS;
- source and canonical IR bytes;
- compile-to-object, link, and end-to-end build time;
- energy measured with calibrated hardware rather than inferred from time.

GCC and Clang expose distinct size and speed optimization modes because the transformations do not have one universal ordering: [GCC optimization options](https://gcc.gnu.org/onlinedocs/gcc-15.1.0/gcc/Optimize-Options.html) and [Clang command guide](https://clang.llvm.org/docs/CommandGuide/clang.html).

## Baseline policy

The project should use these tracks as it grows:

1. Base track: one disclosed flag set per language across all programs.
2. Peak track: per-program tuning, PGO, intrinsics, custom allocators, and batching, all disclosed.
3. Oracle track: hand-derived formulas or assembly for a hot kernel.
4. Domain track: specialized libraries, GPUs, and DSLs with matching semantics.

The historical v0 comparison includes C and Rust loop baselines, Swift and Python context, a Femtobun generic control, and a C formula oracle. The base loop and oracle were not peak-tuned with LTO, PGO, target-CPU flags, or assembly. Zig and GNU GCC were unavailable locally, so the report makes no measured claim about them.

## Fairness rules used in v0

- All implementations compute the same unsigned result for seven checked input values.
- The timed input is dynamic and read from the command line.
- The kernel result and a changing checksum are printed.
- Unsigned multiplication and addition have explicit wrapping semantics.
- Native loops use release optimization.
- Femtobun with its specialization disabled controls for that rewrite while retaining generated C and the shared Clang backend.
- The C formula is a disclosed closed-form algorithmic oracle for the same contract.
- Trials are interleaved in seeded random order.
- Raw samples, commands, first-line compiler versions, sanitized paths, correctness outputs, and summary measurements are retained.
- Machine code was inspected during the original run to confirm a loop remained in the loop baseline and no loop remained in the specialized output. The disassembly was not retained.

Future results should add x86-64, a stable nonbeta operating system, GNU GCC, Zig, more parser and transaction workloads, cache and instruction counters, and a calibrated energy setup. Kalibera and Jones give a rigorous treatment of repetition levels and effect-size confidence intervals in their [benchmarking methodology paper](https://kar.kent.ac.uk/33611/45/p63-kaliber.pdf).

## Buffer evidence in v0.2

Version 0.2 adds the planned runtime-buffer workload. Femtobun, C, and Rust receive the same caller-owned `u64` buffer through one C ABI and one shared driver. Input generation, allocation, validation, and page touching occur before the internal timer. One repetition count is calibrated from C and reused for all variants. An independent Python implementation checks the data digest, every shifted view, and the final checksum.

On the recorded Apple M2 Max run, the Femtobun and C kernels compiled to identical object bytes. Their median times differed by 0.44%, with overlapping empirical sample ranges. This supports C-level code generation for that one fused reduction. It does not support a general speed ranking. The 69-byte module is smaller than the kernel-only C and Rust source files, but canonical IR, authored source, object code, executable size, and deployed dependencies remain separate measurements. See [bench/buffer/README.md](bench/buffer/README.md) and [bench/buffer/results.json](bench/buffer/results.json).

## Parser evidence in v0.3

Version 0.3 adds a real-data Common Log Format parser and reduction workload. Femtobun, C, Rust, and an independent Python oracle produce the same sixteen-value aggregate for the 205,242,368-byte NASA trace. All three native variants scan the complete runtime input and allocate no kernel heap memory.

On the recorded Apple M2 Max run, median in-memory times were 179.465 ms for Femtobun, 200.915 ms for C, and 208.169 ms for Rust. Femtobun's observed median was 10.68% lower than C, but the empirical ranges overlap and no effect-size confidence interval was computed. The fixed Femtobun module was 38 bytes, and its 4,064-byte kernel object was smaller than the C and Rust controls. These are results for one parser, trace, toolchain, and beta operating-system host, not a general language ranking.

The retained result does not isolate which machine-code differences caused the timing gap. Femtobun's implementation strategy is equally available to C and Rust. Bunlog exposes the same kernel as a loopback-only application so a user can analyze a real log and run a calibrated local comparison. Its displayed timings are diagnostic for that input and are not a replacement for the retained benchmark procedure. See [bench/clf/README.md](bench/clf/README.md), [bench/clf/results.json](bench/clf/results.json), and [app/README.md](app/README.md).
