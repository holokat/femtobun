const maxBytes = 2 ** 28;
const fileInput = document.querySelector('#log-file');
const dropZone = document.querySelector('#drop-zone');
const analyzeButton = document.querySelector('#analyze');
const mode = document.querySelector('#mode');
const status = document.querySelector('#status');
const results = document.querySelector('#results');
const progress = document.querySelector('#analysis-progress');
let selectedFile = null;
let analyzing = false;

const format = new Intl.NumberFormat();
const duration = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
const labels = {
  status_1xx: '1xx',
  status_2xx: '2xx',
  status_3xx: '3xx',
  status_4xx: '4xx',
  status_5xx: '5xx',
  status_other: 'Other',
  method_get: 'GET',
  method_head: 'HEAD',
  method_post: 'POST',
  method_other: 'Other'
};
const errorMessages = {
  analysis_busy: 'Another analysis is already running. Try again when it finishes.',
  analysis_timed_out: 'Analysis exceeded the local time limit. Try a smaller log.',
  cleanup_failed: 'Bunlog could not remove its temporary upload. Stop the server and inspect the private runtime folder.',
  incomplete_upload: 'The upload stopped before the complete file arrived. Try again.',
  storage_unavailable: 'Bunlog could not use its private runtime folder.',
  upload_too_large: 'That file is larger than the 256 MiB limit.'
};

function setFile(file) {
  if (!file || analyzing) return;
  if (file.size > maxBytes) {
    selectedFile = null;
    fileInput.value = '';
    document.querySelector('#file-name').textContent = 'Drop a log here, or browse';
    status.textContent = 'That file is larger than the 256 MiB limit.';
    analyzeButton.disabled = true;
    return;
  }
  selectedFile = file;
  document.querySelector('#file-name').textContent = file.name || 'Access log selected';
  status.textContent = `${format.format(file.size)} bytes ready for local analysis.`;
  analyzeButton.disabled = false;
}

fileInput.addEventListener('change', () => setFile(fileInput.files[0]));
['dragenter', 'dragover'].forEach((event) => {
  dropZone.addEventListener(event, (item) => {
    item.preventDefault();
    dropZone.classList.add('is-dragging');
  });
});
['dragleave', 'drop'].forEach((event) => {
  dropZone.addEventListener(event, (item) => {
    item.preventDefault();
    dropZone.classList.remove('is-dragging');
  });
});
dropZone.addEventListener('drop', (event) => setFile(event.dataTransfer.files[0]));

function integer(value) {
  return typeof value === 'bigint' ? value : BigInt(value);
}

function formatTime(nanoseconds) {
  if (nanoseconds >= 1e6) return `${duration.format(nanoseconds / 1e6)} ms`;
  if (nanoseconds >= 1e3) return `${duration.format(nanoseconds / 1e3)} µs`;
  return `${duration.format(nanoseconds)} ns`;
}

function setText(id, value) {
  document.querySelector(id).textContent = format.format(integer(value));
}

function fillBreakdown(id, keys, summary) {
  const items = keys.map((key) => {
    const row = document.createElement('div');
    const label = document.createElement('span');
    const value = document.createElement('strong');
    label.textContent = labels[key];
    value.textContent = format.format(integer(summary[key]));
    row.append(label, value);
    return row;
  });
  document.querySelector(id).replaceChildren(...items);
}

function render(response) {
  const summary = response.summary;
  setText('#valid-records', summary.valid_records);
  setText('#physical-lines', summary.physical_lines);
  setText('#response-bytes', summary.known_response_bytes);
  setText('#malformed-records', summary.malformed_records);
  setText('#missing-bytes', summary.missing_response_bytes);
  document.querySelector('#valid-label').textContent = integer(summary.valid_records) === 1n ? 'valid request' : 'valid requests';
  document.querySelector('#overflow').textContent = summary.byte_sum_overflow ? 'Yes' : 'No';
  const malformed = integer(summary.malformed_records);
  document.querySelector('#headline-note').textContent = `${format.format(malformed)} malformed record${malformed === 1n ? '' : 's'} were excluded from request, status, and method totals.`;
  fillBreakdown('#status-classes', ['status_1xx', 'status_2xx', 'status_3xx', 'status_4xx', 'status_5xx', 'status_other'], summary);
  fillBreakdown('#method-mix', ['method_get', 'method_head', 'method_post', 'method_other'], summary);
  const comparison = document.querySelector('#comparison-panel');
  const rows = document.querySelector('#engine-rows');
  comparison.hidden = response.engines.length < 2;
  rows.replaceChildren();
  const c = response.engines.find((engine) => engine.engine === 'c');
  document.querySelector('#comparison-note').textContent = `Each engine processed the same mapped and prefaulted upload ${format.format(response.passes)} time${response.passes === 1 ? '' : 's'}. The table shows time per pass. These local measurements describe this file, not a general language ranking.`;
  const cPerPass = c ? c.elapsed_ns_total / response.passes : 0;
  response.engines.forEach((engine) => {
    const row = document.createElement('tr');
    const name = document.createElement('td');
    const elapsed = document.createElement('td');
    const throughput = document.createElement('td');
    const relative = document.createElement('td');
    const perPass = engine.elapsed_ns_total / response.passes;
    name.textContent = engine.engine === 'femtobun' ? 'Femtobun' : engine.engine === 'c' ? 'C' : 'Rust';
    elapsed.textContent = formatTime(perPass);
    throughput.textContent = `${duration.format((response.input_bytes * 1e9) / (perPass * 2 ** 20))} MiB/s`;
    relative.textContent = c ? `${duration.format(cPerPass / perPass)}×` : 'Not measured';
    row.append(name, elapsed, throughput, relative);
    rows.append(row);
  });
  results.hidden = false;
  results.classList.remove('is-new');
  void results.offsetWidth;
  results.classList.add('is-new');
  results.scrollIntoView({
    behavior: reducedMotion.matches ? 'auto' : 'smooth',
    block: 'start'
  });
}

analyzeButton.addEventListener('click', async () => {
  if (!selectedFile) return;
  analyzing = true;
  analyzeButton.disabled = true;
  fileInput.disabled = true;
  mode.disabled = true;
  progress.hidden = false;
  const requestedMode = mode.value;
  status.textContent = requestedMode === 'compare' ? 'Building and checking all three native kernels…' : 'Building and running the Femtobun kernel…';
  try {
    const response = await fetch(`/api/analyze?mode=${encodeURIComponent(requestedMode)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: selectedFile
    });
    const payload = await response.json();
    if (!response.ok || payload.ok !== true) throw new Error(payload.error || 'analysis_failed');
    render(payload);
    status.textContent = 'Analysis complete. The temporary upload was removed.';
  } catch (error) {
    const code = error instanceof Error ? error.message : '';
    status.textContent = errorMessages[code] || 'Analysis did not finish. Check that the local native toolchains are installed, then try again.';
  } finally {
    analyzing = false;
    analyzeButton.disabled = false;
    fileInput.disabled = false;
    mode.disabled = false;
    progress.hidden = true;
  }
});
