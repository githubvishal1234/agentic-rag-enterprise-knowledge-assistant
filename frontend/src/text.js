const listFormat = new Intl.ListFormat("en", { type: "conjunction" });

// One plain sentence for the tools the agent used, e.g.
// "Searched for “leave”, then read leave_policy.txt, then calculated 22 - 7".
export function describeTools(calls) {
  const searches = calls
    .filter((call) => call.name === "search_documents")
    .map((call) => `“${call.input.query}”`);
  const reads = [...new Set(calls
    .filter((call) => call.name === "read_document")
    .map((call) => call.input.source))];
  const sums = calls
    .filter((call) => call.name === "calculate")
    .map((call) => call.input.expression);

  const parts = [];
  if (searches.length) parts.push(`searched for ${listFormat.format(searches)}`);
  if (reads.length) parts.push(`read ${listFormat.format(reads)}`);
  if (sums.length) parts.push(`calculated ${listFormat.format(sums)}`);
  if (calls.some((call) => call.name === "query_table")) parts.push("calculated from the tables");
  const statements = [...new Set(calls
    .filter((call) => call.name === "financial_statement")
    .map((call) => `the ${String(call.input.statement).replaceAll("_", " ")}`))];
  if (statements.length) parts.push(`prepared ${listFormat.format(statements)}`);
  if (calls.some((call) => call.name === "list_documents")) parts.push("listed the documents");

  const sentence = parts.join(", then ");
  return sentence && sentence[0].toUpperCase() + sentence.slice(1);
}

// Citation keys like [leave_policy.txt#3] are turned into markers once the
// answer is complete; while it streams, hide them (and a half-arrived one),
// along with tools the model sometimes "cites" like documents: [calculate].
export function withoutCitationKeys(text) {
  return text
    .replace(/\s*[[【]\s*[^[\]【】#]+#\d+(?:\s*[,，]\s*[^[\]【】#,，]+#\d+)*\s*[\]】]/g, "")
    .replace(/\s*[[【](?:calculate|search_documents|read_document|list_documents|list_tables|query_table|financial_statement)(?::[^\]】]*)?[\]】]/g, "")
    .replace(/\s*[[【][^\]】]*$/, "");
}

// Puts a [n](#cite-n) link after each cited segment, before its trailing
// whitespace, so the markdown flows as one text with markers inline. Word
// joiners keep a marker on the line of the word and punctuation it belongs to.
export function withMarkers(segments) {
  return segments
    .map(({ text, citations }) => {
      if (!citations.length) return text;

      const trailing = text.match(/\s*$/)[0];
      const markers = citations
        .map((index) => `\u2060[${index + 1}](#cite-${index + 1})\u2060`)
        .join("");
      return text.slice(0, text.length - trailing.length) + markers + trailing;
    })
    .join("")
    // Models write narrow no-break spaces, which this typeface barely shows.
    .replaceAll("\u202f", "\u00a0");
}

// The answer as plain text with its sources, for pasting elsewhere.
export function copyText(result) {
  const sources = result.citations.map(
    (citation, index) => `[${index + 1}] ${citation.title ?? citation.source}`,
  );
  return sources.length ? `${result.answer}\n\nSources\n${sources.join("\n")}` : result.answer;
}

// Chunks overlap by design; a reader should see each sentence once. Drop the
// repeated text, but keep the cited chunk whole (it is what was quoted).
// Positions restart on every PDF page.
export function withoutOverlap(chunks, citedId) {
  return chunks.map((chunk, index) => {
    const previous = chunks[index - 1];
    const next = chunks[index + 1];
    const start = chunk.start_index;
    const samePage = (other) => other && other.page === chunk.page && other.sheet === chunk.sheet;

    let from = 0;
    let to = chunk.text.length;

    if (chunk.chunk_id !== citedId) {
      if (samePage(previous)) from = Math.max(0, previous.start_index + previous.text.length - start);
      if (samePage(next) && next.chunk_id === citedId) to = Math.min(to, next.start_index - start);
    }

    return { ...chunk, text: chunk.text.slice(from, Math.max(from, to)).trim() };
  });
}

export const fileType = (name) => name.split(".").pop().toUpperCase();

// "leave_policy.txt" -> "leave policy"
export const readableName = (name) =>
  name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");

export function formatBytes(bytes) {
  if (bytes == null) return "Unknown";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

// seconds since the epoch -> "25 Nov 2026"
export const formatDate = (seconds) =>
  seconds == null
    ? "Unknown"
    : new Date(seconds * 1000).toLocaleDateString("en-GB", {
        day: "numeric", month: "short", year: "numeric",
      });
