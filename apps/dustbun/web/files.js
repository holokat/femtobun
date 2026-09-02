const KIB = 1024n;
const MIB = KIB * 1024n;
const GIB = MIB * 1024n;
const TIB = GIB * 1024n;
const PIB = TIB * 1024n;
const EIB = PIB * 1024n;

const EXTENSIONS = new Map();

function addExtensions(category, values) {
  for (const value of values) EXTENSIONS.set(value, category);
}

addExtensions("Video", ["3gp", "avi", "flv", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "webm", "wmv"]);
addExtensions("Images", ["avif", "bmp", "dng", "gif", "heic", "heif", "jpeg", "jpg", "png", "raw", "svg", "tif", "tiff", "webp"]);
addExtensions("Audio", ["aac", "aiff", "alac", "flac", "m4a", "mp3", "ogg", "opus", "wav", "wma"]);
addExtensions("Archives", ["7z", "bz2", "gz", "rar", "tar", "tgz", "xz", "zip", "zst"]);
addExtensions("Documents", ["csv", "doc", "docx", "epub", "key", "md", "numbers", "pages", "pdf", "ppt", "pptx", "rtf", "txt", "xls", "xlsx"]);
addExtensions("Apps and disks", ["app", "dmg", "iso", "pkg"]);
addExtensions("Code and data", ["c", "cc", "cpp", "css", "db", "go", "h", "hpp", "html", "java", "js", "json", "jsx", "mjs", "py", "rs", "sql", "sqlite", "swift", "toml", "ts", "tsx", "xml", "yaml", "yml"]);

export const CATEGORY_ORDER = [
  "Video",
  "Images",
  "Audio",
  "Archives",
  "Documents",
  "Apps and disks",
  "Code and data",
  "Other",
];

export function categoryForName(name) {
  const dot = name.lastIndexOf(".");
  if (dot <= 0 || dot === name.length - 1) return "Other";
  return EXTENSIONS.get(name.slice(dot + 1).toLowerCase()) ?? "Other";
}

export function displayPath(file) {
  return file.webkitRelativePath || file.name;
}

export function selectionLabel(files) {
  if (!files.length) return "No files selected";
  let root;
  for (const file of files) {
    const path = file.webkitRelativePath;
    if (!path) {
      root = undefined;
      break;
    }
    const separator = path.indexOf("/");
    const candidate = separator === -1 ? path : path.slice(0, separator);
    if (root === undefined) root = candidate;
    else if (root !== candidate) {
      root = undefined;
      break;
    }
  }
  if (root !== undefined) return root;
  return files.length === 1 ? files[0].name : "Selected files";
}

export function pushLargest(items, file, limit = 10) {
  const candidate = { name: displayPath(file), size: BigInt(file.size) };
  let low = 0;
  let high = items.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (items[middle].size >= candidate.size) low = middle + 1;
    else high = middle;
  }
  items.splice(low, 0, candidate);
  if (items.length > limit) items.pop();
}

export function formatBytes(value) {
  const bytes = typeof value === "bigint" ? value : BigInt(value);
  if (bytes < KIB) return `${bytes.toLocaleString()} B`;
  const units = [
    [EIB, "EiB"],
    [PIB, "PiB"],
    [TIB, "TiB"],
    [GIB, "GiB"],
    [MIB, "MiB"],
    [KIB, "KiB"],
  ];
  for (const [unit, label] of units) {
    if (bytes >= unit) {
      const hundredths = (bytes * 100n + unit / 2n) / unit;
      const whole = hundredths / 100n;
      const fraction = (hundredths % 100n).toString().padStart(2, "0");
      return `${whole.toLocaleString()}.${fraction} ${label}`;
    }
  }
  return `${bytes.toLocaleString()} B`;
}

export function formatExactBytes(value) {
  const bytes = typeof value === "bigint" ? value : BigInt(value);
  return `${bytes.toLocaleString()} ${bytes === 1n ? "byte" : "bytes"}`;
}

export function materializeFiles(fileList, maxItems) {
  const length = fileList?.length;
  if (!Number.isSafeInteger(length) || length < 0) {
    throw new RangeError("The browser reported an invalid file count.");
  }
  if (!Number.isSafeInteger(maxItems) || maxItems < 0) {
    throw new RangeError("The kernel reported an invalid file limit.");
  }
  if (length > maxItems) {
    throw new RangeError(`Dustbun supports at most ${maxItems.toLocaleString()} files at once.`);
  }
  const files = Array.from(fileList);
  if (files.length !== length) {
    throw new Error("The browser selection changed while Dustbun was reading it.");
  }
  return files;
}

export function percentage(part, total) {
  if (total === 0n) return 0;
  return Number((part * 10_000n) / total) / 100;
}

export function fileCountLabel(count) {
  return `${count.toLocaleString()} ${count === 1 ? "file" : "files"}`;
}
