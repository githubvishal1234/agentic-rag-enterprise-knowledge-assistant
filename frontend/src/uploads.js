// Adding many files: what to send, in which requests, and how to read a drop.

export const SUPPORTED = [".txt", ".pdf", ".docx", ".csv", ".xlsx", ".zip"];
export const MAX_FILE_BYTES = 50 * 1024 * 1024;
const MAX_FILES_PER_REQUEST = 100; // the server's limit
const MAX_REQUEST_BYTES = 100 * 1024 * 1024;

const extension = (name) => name.slice(name.lastIndexOf(".")).toLowerCase();

// Why a file won't be sent, or null. The server checks again.
export function problemWith(file) {
  if (!SUPPORTED.includes(extension(file.name))) {
    return "Supported types: .txt, .pdf, .docx, .csv, .xlsx, or a .zip of them";
  }
  if (file.size > MAX_FILE_BYTES) return "Larger than 50 MB";
  return null;
}

// Files split into requests of at most 100 files and about 100 MB.
export function inRequests(files) {
  const requests = [];
  let current = [];
  let bytes = 0;

  for (const file of files) {
    if (current.length && (current.length >= MAX_FILES_PER_REQUEST || bytes + file.size > MAX_REQUEST_BYTES)) {
      requests.push(current);
      current = [];
      bytes = 0;
    }
    current.push(file);
    bytes += file.size;
  }
  if (current.length) requests.push(current);
  return requests;
}

// Every file in a drop, including those inside dropped folders. Hidden files
// such as .DS_Store are left out.
export async function filesFromDrop(dataTransfer) {
  const entries = [...dataTransfer.items]
    .map((item) => item.webkitGetAsEntry?.())
    .filter(Boolean);
  if (!entries.length) return [...dataTransfer.files];

  const files = [];
  async function walk(entry) {
    if (entry.name.startsWith(".")) return;
    if (entry.isFile) {
      files.push(await new Promise((resolve, reject) => entry.file(resolve, reject)));
      return;
    }
    const reader = entry.createReader();
    // readEntries returns at most 100 at a time; call until it returns none.
    for (;;) {
      const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) break;
      for (const child of batch) await walk(child);
    }
  }
  for (const entry of entries) await walk(entry);
  return files;
}

// Totals over every upload in the list, for the summary line.
export function summarize(groups) {
  const counts = { sending: 0, waiting: 0, reading: 0, added: 0, duplicate: 0, failed: 0 };
  for (const group of groups) {
    for (const file of group.files) {
      if (file.status in counts) counts[file.status] += 1;
    }
  }
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const finished = counts.added + counts.duplicate + counts.failed;
  return { counts, total, finished, busy: finished < total };
}
