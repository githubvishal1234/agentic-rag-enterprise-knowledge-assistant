import assert from "node:assert/strict";
import test from "node:test";
import {
  copyText, describeTools, formatBytes, withMarkers, withoutCitationKeys, withoutOverlap,
} from "./text.js";

test("citation keys are hidden while streaming, in every form seen from models", () => {
  for (const [given, expected] of [
    ["You get 22 days [a.txt#0]. Use [a.txt#1, b.pdf#2] now", "You get 22 days. Use now"],
    ["Up to 5 days【a.txt#2】. VPN【a.txt#1，b.pdf#2】 now【leave_po", "Up to 5 days. VPN now"],
    ["Six months [ a.txt#0 ].", "Six months."],
    ["15 days left [a.txt#0][calculate] now", "15 days left now"],
    ["It is 5【calculate:output】.", "It is 5."],
    ["Partial answer [leave_po", "Partial answer"],
    ["A normal [link](https://x.y) stays", "A normal [link](https://x.y) stays"],
  ]) {
    assert.equal(withoutCitationKeys(given), expected);
  }
});

test("tools become one sentence", () => {
  assert.equal(describeTools([]), "");
  assert.equal(
    describeTools([
      { name: "search_documents", input: { query: "a" } },
      { name: "search_documents", input: { query: "b" } },
      { name: "calculate", input: { expression: "22 - 7" } },
    ]),
    "Searched for “a” and “b”, then calculated 22 - 7",
  );
});

test("table tools are described without their SQL", () => {
  assert.equal(
    describeTools([
      { name: "list_tables", input: {} },
      { name: "query_table", input: { sql: "SELECT 1" } },
      { name: "financial_statement", input: { statement: "balance_sheet" } },
    ]),
    "Calculated from the tables, then prepared the balance sheet",
  );
});

test("markers go before trailing whitespace", () => {
  assert.equal(
    withMarkers([{ text: "22\u202fA.\n\n", citations: [0, 1] }, { text: "B", citations: [] }]),
    "22\u00a0A.\u2060[1](#cite-1)\u2060\u2060[2](#cite-2)\u2060\n\nB",
  );
});

test("overlapping chunks show each character once and keep the cited chunk whole", () => {
  const full = "abcdefghijklmnopqrstuvwxyz";
  const chunks = [[0, 12], [8, 20], [16, 26]].map(([a, b], i) => ({
    chunk_id: i, start_index: a, text: full.slice(a, b),
  }));

  for (const cited of [null, 0, 1, 2]) {
    const shown = withoutOverlap(chunks, cited);
    assert.equal(shown.map((c) => c.text).join(""), full, `cited ${cited}`);
    if (cited !== null) assert.equal(shown[cited].text, chunks[cited].text);
  }
});

test("chunks on different PDF pages are never trimmed against each other", () => {
  const chunks = [
    { chunk_id: 0, page: 1, start_index: 0, text: "page one" },
    { chunk_id: 1, page: 2, start_index: 0, text: "page two" },
  ];
  assert.deepEqual(withoutOverlap(chunks, null).map((c) => c.text), ["page one", "page two"]);
});

test("copied text lists its sources", () => {
  assert.equal(
    copyText({ answer: "22 days.", citations: [{ title: "leave.txt (chunk 0)" }] }),
    "22 days.\n\nSources\n[1] leave.txt (chunk 0)",
  );
  assert.equal(copyText({ answer: "Not found.", citations: [] }), "Not found.");
});

test("sizes", () => {
  assert.deepEqual([null, 512, 2048, 3 * 1024 * 1024].map(formatBytes), ["Unknown", "512 B", "2.0 KB", "3.0 MB"]);
});

test("bulk uploads are split into requests the server accepts", async () => {
  const { inRequests, problemWith, summarize } = await import("./uploads.js");
  const file = (name, size = 10) => ({ name, size });

  const many = Array.from({ length: 250 }, (_, n) => file(`${n}.txt`));
  assert.deepEqual(inRequests(many).map((r) => r.length), [100, 100, 50]);

  const big = [file("a.pdf", 60e6), file("b.pdf", 60e6), file("c.pdf", 1)];
  assert.deepEqual(inRequests(big).map((r) => r.map((f) => f.name)), [["a.pdf"], ["b.pdf", "c.pdf"]]);

  assert.equal(problemWith(file("Ledger.XLSX")), null);
  assert.equal(problemWith(file("all.zip")), null);
  assert.match(problemWith(file("photo.png")), /Supported types/);
  assert.match(problemWith(file("huge.pdf", 51 * 1024 * 1024)), /50 MB/);

  const groups = [{ files: [{ status: "added" }, { status: "failed" }, { status: "unpacked" }] }, { files: [{ status: "reading" }] }];
  assert.deepEqual(summarize(groups), {
    counts: { sending: 0, waiting: 0, reading: 1, added: 1, duplicate: 0, failed: 1 },
    total: 3, finished: 2, busy: true,
  });
});
