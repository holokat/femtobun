import { CheckedSumKernel } from "/kernel.js";
import {
  CATEGORY_ORDER,
  categoryForName,
  fileCountLabel,
  formatBytes,
  formatExactBytes,
  materializeFiles,
  percentage,
  pushLargest,
  selectionLabel,
} from "/files.js";

const elements = {
  pickerCard: document.querySelector("#pickerCard"),
  chooseFolder: document.querySelector("#chooseFolder"),
  chooseFiles: document.querySelector("#chooseFiles"),
  folderInput: document.querySelector("#folderInput"),
  fileInput: document.querySelector("#fileInput"),
  status: document.querySelector("#status"),
  errorCard: document.querySelector("#errorCard"),
  errorMessage: document.querySelector("#errorMessage"),
  results: document.querySelector("#results"),
  clearResults: document.querySelector("#clearResults"),
  selectionName: document.querySelector("#selectionName"),
  totalSize: document.querySelector("#totalSize"),
  totalDetail: document.querySelector("#totalDetail"),
  fileCount: document.querySelector("#fileCount"),
  emptyCount: document.querySelector("#emptyCount"),
  largestSize: document.querySelector("#largestSize"),
  largestName: document.querySelector("#largestName"),
  breakdownList: document.querySelector("#breakdownList"),
  largestList: document.querySelector("#largestList"),
  receipt: document.querySelector("#receipt"),
  engineName: document.querySelector("#engineName"),
  kernelTime: document.querySelector("#kernelTime"),
  moduleReceipt: document.querySelector("#moduleReceipt"),
  wasmReceipt: document.querySelector("#wasmReceipt"),
  memoryReceipt: document.querySelector("#memoryReceipt"),
};

let kernelPromise;
let busy = false;

function kernel() {
  kernelPromise ??= CheckedSumKernel.load();
  return kernelPromise;
}

function setBusy(value) {
  busy = value;
  elements.chooseFolder.disabled = value;
  elements.chooseFiles.disabled = value;
  elements.clearResults.disabled = value;
  elements.pickerCard.classList.toggle("is-busy", value);
}

function setStatus(message) {
  elements.status.textContent = message;
}

function hideError() {
  elements.errorCard.hidden = true;
  elements.errorMessage.textContent = "";
}

function showError(error) {
  const message = error instanceof Error ? error.message : "An unexpected error occurred.";
  elements.errorMessage.textContent = message;
  elements.errorCard.hidden = false;
  setStatus("");
}

function nextFrame() {
  return new Promise((resolve) => requestAnimationFrame(resolve));
}

function scrollBehavior() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}

async function inspectFiles(fileList) {
  if (busy) return;
  const reportedCount = fileList?.length;
  if (!Number.isSafeInteger(reportedCount) || reportedCount < 0) {
    showError(new RangeError("The browser reported an invalid file count."));
    return;
  }
  if (reportedCount === 0) {
    setStatus("No files were available in that selection.");
    return;
  }
  hideError();
  setBusy(true);
  elements.results.hidden = true;
  setStatus(`Preparing ${fileCountLabel(reportedCount)}…`);
  try {
    const sumKernel = await kernel();
    const files = materializeFiles(fileList, sumKernel.metadata.max_items);
    setStatus(`Reading sizes for ${fileCountLabel(files.length)}…`);
    const categories = new Map(CATEGORY_ORDER.map((name) => [name, []]));
    const largest = [];
    let emptyFiles = 0;
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      if (!Number.isSafeInteger(file.size) || file.size < 0) {
        throw new RangeError("The browser reported a file size that cannot be represented exactly.");
      }
      categories.get(categoryForName(file.name)).push(file.size);
      pushLargest(largest, file);
      if (file.size === 0) emptyFiles += 1;
      if (index > 0 && index % 5000 === 0) {
        setStatus(`Reading sizes… ${Math.round((index / files.length) * 100)}%`);
        await nextFrame();
      }
    }

    setStatus("Adding everything up with Femtobun…");
    await nextFrame();
    const breakdown = [];
    let elapsedMs = 0;
    let countedFiles = 0;
    for (const name of CATEGORY_ORDER) {
      const values = categories.get(name);
      if (!values.length) continue;
      const result = sumKernel.sum(values);
      if (result.overflow) throw new RangeError("A category total exceeded the 64-bit result range.");
      breakdown.push({ name, bytes: result.sum, count: values.length });
      countedFiles += values.length;
      elapsedMs += result.elapsedMs;
    }
    if (countedFiles !== files.length) {
      throw new Error("The category file counts did not match the selection.");
    }
    const totalResult = sumKernel.sum(breakdown.map((item) => item.bytes));
    elapsedMs += totalResult.elapsedMs;
    if (totalResult.overflow) {
      throw new RangeError("The selected files total more than an unsigned 64-bit byte count.");
    }
    renderResults({
      files,
      total: totalResult.sum,
      emptyFiles,
      largest,
      breakdown,
      elapsedMs,
      metadata: sumKernel.metadata,
    });
    setStatus(`Finished checking ${fileCountLabel(files.length)}.`);
  } catch (error) {
    showError(error);
  } finally {
    setBusy(false);
  }
}

function renderResults({ files, total, emptyFiles, largest, breakdown, elapsedMs, metadata }) {
  elements.selectionName.textContent = selectionLabel(files);
  elements.selectionName.dir = "auto";
  elements.totalSize.textContent = formatBytes(total);
  elements.totalDetail.textContent = `${formatExactBytes(total)} across ${fileCountLabel(files.length)}`;
  elements.fileCount.textContent = files.length.toLocaleString();
  elements.emptyCount.textContent = emptyFiles
    ? `${fileCountLabel(emptyFiles)} with no data`
    : "No empty files";
  elements.largestSize.textContent = largest.length ? formatBytes(largest[0].size) : "0 B";
  elements.largestName.textContent = largest.length ? largest[0].name : "None";
  elements.largestName.title = largest.length ? largest[0].name : "";
  elements.largestName.dir = "auto";

  elements.breakdownList.replaceChildren();
  for (const item of breakdown.sort((left, right) => (left.bytes > right.bytes ? -1 : left.bytes < right.bytes ? 1 : 0))) {
    const row = document.createElement("article");
    row.className = "breakdown-row";
    const heading = document.createElement("div");
    heading.className = "breakdown-heading";
    const name = document.createElement("strong");
    name.textContent = item.name;
    const value = document.createElement("span");
    value.textContent = `${formatBytes(item.bytes)} · ${fileCountLabel(item.count)}`;
    heading.append(name, value);
    const progress = document.createElement("progress");
    progress.max = 100;
    progress.value = percentage(item.bytes, total);
    progress.setAttribute("aria-label", `${item.name}: ${value.textContent}`);
    row.append(heading, progress);
    elements.breakdownList.append(row);
  }

  elements.largestList.replaceChildren();
  for (const item of largest) {
    const row = document.createElement("li");
    const name = document.createElement("span");
    name.className = "largest-file-name";
    name.textContent = item.name;
    name.title = item.name;
    name.dir = "auto";
    const size = document.createElement("strong");
    size.textContent = formatBytes(item.size);
    row.append(name, size);
    elements.largestList.append(row);
  }

  elements.engineName.textContent = metadata.engine;
  elements.kernelTime.textContent = elapsedMs < 0.01 ? "Less than 0.01 ms" : `${elapsedMs.toFixed(3)} ms`;
  elements.moduleReceipt.textContent = `${metadata.module_bytes} bytes · ${metadata.module_sha256.slice(0, 12)}…`;
  elements.wasmReceipt.textContent = `${metadata.wasm_bytes.toLocaleString()} bytes · ${metadata.wasm_sha256.slice(0, 12)}…`;
  elements.memoryReceipt.textContent = `${formatBytes(metadata.initial_memory_bytes)} initially · ${formatBytes(metadata.max_memory_bytes)} limit`;
  elements.receipt.open = false;
  elements.results.hidden = false;
  elements.results.classList.remove("is-visible");
  requestAnimationFrame(() => elements.results.classList.add("is-visible"));
  elements.results.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
}

function clearResults() {
  if (busy) return;
  elements.results.classList.remove("is-visible");
  window.setTimeout(() => {
    elements.results.hidden = true;
    elements.breakdownList.replaceChildren();
    elements.largestList.replaceChildren();
  }, window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 150);
  elements.folderInput.value = "";
  elements.fileInput.value = "";
  hideError();
  setStatus("");
  elements.chooseFolder.focus();
  window.scrollTo({ top: 0, behavior: scrollBehavior() });
}

elements.chooseFolder.addEventListener("click", () => elements.folderInput.click());
elements.chooseFiles.addEventListener("click", () => elements.fileInput.click());
elements.folderInput.addEventListener("change", (event) => inspectFiles(event.target.files));
elements.fileInput.addEventListener("change", (event) => inspectFiles(event.target.files));
elements.clearResults.addEventListener("click", clearResults);

kernel().catch((error) => {
  kernelPromise = undefined;
  showError(error);
});
