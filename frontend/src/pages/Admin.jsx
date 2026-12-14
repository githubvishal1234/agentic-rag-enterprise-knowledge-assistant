import { useState } from "react";
import Loading from "../components/Loading.jsx";
import { ROLE_NAMES } from "../roles.js";
import { formatBytes } from "../text.js";
import { useLoaded } from "../useLoaded.js";

const when = (seconds) =>
  new Date(seconds * 1000).toLocaleString("en-GB", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
const STATUS = {
  answered: "Answered", not_found: "Not in the documents", gave_up: "Couldn't finish",
  error: "Failed", stopped: "Left early",
};
const VIEWS = {
  all: ["All questions", () => true],
  wrong: ["Rated wrong", (row) => row.rating === "down"],
  unanswered: ["Not answered", (row) => row.status !== "answered"],
};

export default function Admin({ onExpired }) {
  const [tab, setTab] = useState("queries");

  return (
    <main className="page documents">
      <div className="documents-inner">
        <h1>Admin</h1>
        <p className="lead">
          What people asked, how it went, every upload, and who changed what. Only admins see
          this page.
        </p>
        <div className="tabs" role="group" aria-label="View">
          <button aria-pressed={tab === "queries"} onClick={() => setTab("queries")}>Questions</button>
          <button aria-pressed={tab === "uploads"} onClick={() => setTab("uploads")}>Uploads</button>
          <button aria-pressed={tab === "changes"} onClick={() => setTab("changes")}>Changes</button>
        </div>
        {tab === "queries" ? <Queries onExpired={onExpired} />
          : tab === "uploads" ? <Uploads onExpired={onExpired} />
            : <Changes onExpired={onExpired} />}
      </div>
    </main>
  );
}

function Queries({ onExpired }) {
  const { data, error, reload } = useLoaded("/admin/queries", onExpired);
  const [view, setView] = useState("all");

  if (!data) return <Loading error={error} reload={reload} />;
  if (data.length === 0) return <p className="empty">No questions have been asked yet.</p>;
  const rows = data.filter(VIEWS[view][1]);

  return (
    <>
      <div className="filters">
        <label>
          <span>Show</span>
          <select value={view} onChange={(event) => setView(event.target.value)}>
            {Object.entries(VIEWS).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <p className="muted" role="status">
          {rows.length} of the latest {data.length}
        </p>
      </div>
      {rows.length === 0 && <p className="empty">None of the latest questions match.</p>}
      <ul className="log">
        {rows.map((row) => (
          <li key={row.id}>
            <p className="log-title">{row.question}</p>
            <p className="log-meta">
              <span className={row.status === "error" ? "error-text" : undefined}>{STATUS[row.status]}</span>
              <span>{when(row.at)}</span>
              <span>{row.seconds.toFixed(1)} s</span>
              {row.input_tokens != null && (
                <span>{(row.input_tokens + row.output_tokens).toLocaleString("en-US")} tokens</span>
              )}
              <span>{row.citations} {row.citations === 1 ? "source" : "sources"}</span>
              <span>{ROLE_NAMES[row.role] ?? row.role}</span>
              {row.model && <span>{row.model}</span>}
              {row.rating && <strong>Rated {row.rating === "up" ? "right" : "wrong"}</strong>}
            </p>
            {row.comment && <p className="log-comment">{row.comment}</p>}
            {row.error && <p className="error-text">{row.error}</p>}
          </li>
        ))}
      </ul>
    </>
  );
}

function Uploads({ onExpired }) {
  const { data, error, reload } = useLoaded("/admin/uploads", onExpired);

  if (!data) return <Loading error={error} reload={reload} />;
  if (data.length === 0) return <p className="empty">No uploads since the log began.</p>;

  return (
    <ul className="log">
      {data.map((row) => (
        <li key={row.id}>
          <p className="log-title">{row.source}</p>
          <p className="log-meta">
            <span className={row.status === "failed" ? "error-text" : undefined}>
              {row.status === "failed" ? "Failed" : "Added"}
            </span>
            <span>{when(row.at)}</span>
            <span>{formatBytes(row.size_bytes)}</span>
            {row.chunks != null && <span>{row.chunks} {row.chunks === 1 ? "passage" : "passages"}</span>}
            {row.tables > 0 && <span>{row.tables} {row.tables === 1 ? "table" : "tables"}</span>}
            <span>{row.seconds.toFixed(1)} s</span>
          </p>
          {row.error && <p className="error-text">{row.error}</p>}
        </li>
      ))}
    </ul>
  );
}

// Who changed what: people, access, documents, branding, the plan.
function Changes({ onExpired }) {
  const { data, error, reload } = useLoaded("/admin/changes", onExpired);

  if (!data) return <Loading error={error} reload={reload} />;
  if (data.length === 0) return <p className="empty">No changes recorded yet.</p>;

  return (
    <ul className="log">
      {data.map((row, index) => (
        <li key={`${row.at}-${index}`}>
          <p className="log-title">{row.action}</p>
          <p className="log-meta">
            <span>{row.actor}</span>
            <span>{when(row.at)}</span>
          </p>
        </li>
      ))}
    </ul>
  );
}
