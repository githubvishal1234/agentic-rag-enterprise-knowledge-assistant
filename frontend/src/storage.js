// What this browser remembers. Storage can be unavailable (private windows,
// blocked site data); then we just forget when the page closes.

const THREAD_KEY = "knowledge-assistant-thread";
const HISTORY_KEY = "knowledge-assistant-history";

function read(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key, value) {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch {
    // Not saved.
  }
}

// The current conversation's id, so a reload picks it back up.
export const savedThread = () => read(THREAD_KEY);
export const saveThread = (threadId) => write(THREAD_KEY, threadId);

// Conversations started in this browser, newest first: [{ id, title }].
// Kept per browser, not on the server, because everyone shares a password.
export function loadHistory() {
  try {
    return JSON.parse(read(HISTORY_KEY)) ?? [];
  } catch {
    return [];
  }
}

export const storeHistory = (history) =>
  write(HISTORY_KEY, history.length ? JSON.stringify(history) : null);
