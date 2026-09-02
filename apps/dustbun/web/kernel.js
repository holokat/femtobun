const PAGE_BYTES = 65_536;
const RESULT_BYTES = 16;
const U64_MAX = (1n << 64n) - 1n;
const EXPECTED_MODULE_BYTES = 40;
const EXPECTED_MODULE_SHA256 = "36ca9613b96775e9127f8716b196cc928b74e5e2057051fc13f00ed1cae50029";
const EXPECTED_MAX_ITEMS = 4_194_304;
const EXPECTED_INITIAL_MEMORY_BYTES = 128 * 1024;
const EXPECTED_MAX_MEMORY_BYTES = 64 * 1024 * 1024;

function align(value, alignment) {
  return Math.ceil(value / alignment) * alignment;
}

function bytesToHex(bytes) {
  return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
}

function assertMetadata(value) {
  const required = [
    "engine",
    "initial_memory_bytes",
    "max_items",
    "max_memory_bytes",
    "module_bytes",
    "module_sha256",
    "program_id",
    "result_slots",
    "schema",
    "source_bytes",
    "source_sha256",
    "wasm_bytes",
    "wasm_sha256",
  ];
  if (
    value === null ||
    typeof value !== "object" ||
    Object.keys(value).sort().join("\0") !== required.sort().join("\0") ||
    value.schema !== "dustbun.kernel/1" ||
    value.engine !== "Femtobun 0.4 WebAssembly" ||
    value.program_id !== "checked_sum" ||
    value.module_bytes !== EXPECTED_MODULE_BYTES ||
    value.module_sha256 !== EXPECTED_MODULE_SHA256 ||
    value.max_items !== EXPECTED_MAX_ITEMS ||
    value.initial_memory_bytes !== EXPECTED_INITIAL_MEMORY_BYTES ||
    value.max_memory_bytes !== EXPECTED_MAX_MEMORY_BYTES ||
    !Array.isArray(value.result_slots) ||
    value.result_slots.join("\0") !== "wrapping_sum\0overflow"
  ) {
    throw new Error("The kernel receipt is invalid.");
  }
  for (const field of ["source_bytes", "wasm_bytes"]) {
    if (!Number.isSafeInteger(value[field]) || value[field] <= 0) {
      throw new Error("The kernel receipt is invalid.");
    }
  }
  for (const field of ["module_sha256", "source_sha256", "wasm_sha256"]) {
    if (typeof value[field] !== "string" || !/^[0-9a-f]{64}$/.test(value[field])) {
      throw new Error("The kernel receipt is invalid.");
    }
  }
  return value;
}

export class CheckedSumKernel {
  constructor(instance, metadata) {
    this.metadata = metadata;
    this.memory = instance.exports.memory;
    this.kernel = instance.exports.fbu_kernel;
    const heapBase = instance.exports.__heap_base;
    this.inputPointer = align(Number(heapBase?.value ?? heapBase), 8);
    if (!(this.memory instanceof WebAssembly.Memory) || typeof this.kernel !== "function") {
      throw new Error("The WebAssembly kernel has an unexpected interface.");
    }
    if (this.memory.buffer.byteLength !== metadata.initial_memory_bytes) {
      throw new Error("The WebAssembly memory does not match its declared initial size.");
    }
    if (!Number.isSafeInteger(this.inputPointer) || this.inputPointer < 8) {
      throw new Error("The WebAssembly heap base is invalid.");
    }
  }

  static async load() {
    const [metadataResponse, wasmResponse] = await Promise.all([
      fetch("/kernel-meta.json", { cache: "no-store" }),
      fetch("/kernel.wasm", { cache: "no-store" }),
    ]);
    if (!metadataResponse.ok || !wasmResponse.ok) {
      throw new Error("The Femtobun kernel is unavailable.");
    }
    const metadata = assertMetadata(await metadataResponse.json());
    const wasmBytes = new Uint8Array(await wasmResponse.arrayBuffer());
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", wasmBytes));
    if (bytesToHex(digest) !== metadata.wasm_sha256 || wasmBytes.length !== metadata.wasm_bytes) {
      throw new Error("The Femtobun kernel does not match its build receipt.");
    }
    const { instance } = await WebAssembly.instantiate(wasmBytes, {});
    const loaded = new CheckedSumKernel(instance, metadata);
    loaded.selfTest();
    return loaded;
  }

  selfTest() {
    const empty = this.sum([]);
    const wrapped = this.sum([U64_MAX, 1n]);
    if (
      empty.sum !== 0n ||
      empty.overflow ||
      wrapped.sum !== 0n ||
      !wrapped.overflow
    ) {
      throw new Error("The Femtobun kernel failed its startup check.");
    }
  }

  sum(values) {
    const length = values.length;
    if (!Number.isSafeInteger(length) || length > this.metadata.max_items) {
      throw new RangeError(`Dustbun supports at most ${this.metadata.max_items.toLocaleString()} files at once.`);
    }
    const inputBytes = length * 8;
    const outputPointer = align(this.inputPointer + inputBytes, 8);
    const requiredBytes = outputPointer + RESULT_BYTES;
    if (requiredBytes > this.metadata.max_memory_bytes) {
      throw new RangeError("The selected values exceed Dustbun's WebAssembly memory limit.");
    }
    if (requiredBytes > this.memory.buffer.byteLength) {
      this.memory.grow(Math.ceil((requiredBytes - this.memory.buffer.byteLength) / PAGE_BYTES));
    }
    const view = new DataView(this.memory.buffer);
    for (let index = 0; index < length; index += 1) {
      const value = typeof values[index] === "bigint" ? values[index] : BigInt(values[index]);
      if (value < 0n || value > U64_MAX) {
        throw new RangeError("Every file size must fit in an unsigned 64-bit integer.");
      }
      view.setBigUint64(this.inputPointer + index * 8, value, true);
    }
    view.setBigUint64(outputPointer, 0n, true);
    view.setBigUint64(outputPointer + 8, 0n, true);
    const started = performance.now();
    this.kernel(this.inputPointer, BigInt(length), outputPointer);
    const elapsedMs = performance.now() - started;
    const sum = view.getBigUint64(outputPointer, true);
    const overflowValue = view.getBigUint64(outputPointer + 8, true);
    if (overflowValue > 1n) {
      throw new Error("The Femtobun kernel returned an invalid overflow flag.");
    }
    return { sum, overflow: overflowValue === 1n, elapsedMs };
  }
}
