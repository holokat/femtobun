import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  categoryForName,
  fileCountLabel,
  formatBytes,
  formatExactBytes,
  materializeFiles,
  percentage,
  pushLargest,
  selectionLabel,
} from "../web/files.js";
import { CheckedSumKernel } from "../web/kernel.js";

const directory = path.dirname(fileURLToPath(import.meta.url));
const web = path.resolve(directory, "../web");
const metadata = JSON.parse(fs.readFileSync(path.join(web, "kernel-meta.json"), "utf8"));
const wasm = fs.readFileSync(path.join(web, "kernel.wasm"));

assert.equal(crypto.createHash("sha256").update(wasm).digest("hex"), metadata.wasm_sha256);
const { instance } = await WebAssembly.instantiate(wasm, {});
const kernel = new CheckedSumKernel(instance, metadata);
kernel.selfTest();
assert.deepEqual(
  { sum: kernel.sum([1, 2, 3, 4]).sum, overflow: kernel.sum([1, 2, 3, 4]).overflow },
  { sum: 10n, overflow: false },
);
assert.deepEqual(
  { sum: kernel.sum([(1n << 64n) - 1n, 2n]).sum, overflow: kernel.sum([(1n << 64n) - 1n, 2n]).overflow },
  { sum: 1n, overflow: true },
);
assert.throws(() => kernel.sum([1.5]), RangeError);
assert.throws(() => kernel.sum([-1n]), RangeError);
assert.throws(() => kernel.sum([1n << 64n]), RangeError);
assert.throws(() => kernel.sum({ length: metadata.max_items + 1 }), RangeError);

assert.equal(categoryForName("clip.MOV"), "Video");
assert.equal(categoryForName("portrait.heic"), "Images");
assert.equal(categoryForName("archive.tar.gz"), "Archives");
assert.equal(categoryForName("Makefile"), "Other");
assert.equal(formatBytes(0n), "0 B");
assert.equal(formatBytes(1536n), "1.50 KiB");
assert.equal(formatBytes(1024n ** 3n), "1.00 GiB");
assert.equal(formatExactBytes(1n), "1 byte");
assert.equal(formatExactBytes(1025n), "1,025 bytes");
assert.equal(percentage(1n, 4n), 25);
assert.equal(percentage(10n, 0n), 0);
assert.equal(fileCountLabel(1), "1 file");
assert.equal(fileCountLabel(2), "2 files");

const oversizedSelection = {
  length: metadata.max_items + 1,
  [Symbol.iterator]() {
    throw new Error("oversized selection was materialized");
  },
};
assert.throws(() => materializeFiles(oversizedSelection, metadata.max_items), /at most/);

const folderFiles = [
  { name: "a.txt", size: 1, webkitRelativePath: "Folder/a.txt" },
  { name: "b.mov", size: 9, webkitRelativePath: "Folder/b.mov" },
  { name: "c.pdf", size: 4, webkitRelativePath: "Folder/c.pdf" },
];
assert.equal(selectionLabel(folderFiles), "Folder");
const largest = [];
for (const file of folderFiles) pushLargest(largest, file, 2);
assert.deepEqual(largest.map((item) => item.name), ["Folder/b.mov", "Folder/c.pdf"]);

console.log("Dustbun web tests passed");
