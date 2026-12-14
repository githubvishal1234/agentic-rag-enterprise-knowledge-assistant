function makeError(status, body) {
  const error = new Error(
    typeof body?.detail === "string"
      ? body.detail
      : `The server returned an error (${status}).`,
  );
  error.status = status;
  return error;
}

async function errorFrom(response) {
  return makeError(response.status, await response.json().catch(() => null));
}

// fetch rejects with browser wording ("Failed to fetch"); say what happened.
async function send(path, options) {
  const response = await fetch(path, options).catch(() => {
    throw new Error("Can't reach the server.");
  });
  if (!response.ok) throw await errorFrom(response);
  return response;
}

export async function request(path, options) {
  return (await send(path, options)).json();
}

// POST /chat/stream and call onEvent for each Server-Sent Event as it
// arrives. (EventSource can't send a POST body, so read the stream directly.)
export async function streamChat(body, onEvent) {
  const response = await send("/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";

  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;

    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop();

    for (const event of events) {
      const data = event.split("\n").find((line) => line.startsWith("data: "));
      if (data) onEvent(JSON.parse(data.slice(6)));
    }
  }
}

// Sends files to /ingest/batch with XMLHttpRequest, because fetch can't
// report upload progress. onProgress gets 0..1. Resolves with the job.
// groupIds limits who can read the files (none: everyone in the company).
export function uploadFiles(files, onProgress, groupIds = []) {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    for (const file of files) form.append("files", file, file.name);
    for (const id of groupIds) form.append("group_ids", id);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/ingest/batch");
    xhr.responseType = "json";
    xhr.upload.onprogress = (event) =>
      event.lengthComputable && onProgress(event.loaded / event.total);
    xhr.onload = () =>
      xhr.status < 300 ? resolve(xhr.response) : reject(makeError(xhr.status, xhr.response));
    xhr.onerror = () => reject(new Error("The upload didn't reach the server."));
    xhr.send(form);
  });
}
