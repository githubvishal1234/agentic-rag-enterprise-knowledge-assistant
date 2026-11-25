import { useEffect, useRef, useState } from "react";
import { fileType, formatBytes, formatDate } from "../text.js";

export default function Documents({
  documents, uploads, canEdit, onUpload, onDismiss, onRemove, onReload, onPreview,
}) {
  const [search, setSearch] = useState("");
  const [type, setType] = useState("");
  const [removing, setRemoving] = useState(null);

  const types = [...new Set((documents ?? []).map((doc) => fileType(doc.source)))].sort();
  // A type whose last document was removed no longer filters anything.
  const activeType = types.includes(type) ? type : "";
  const shown = (documents ?? []).filter(
    (doc) =>
      doc.source.toLowerCase().includes(search.trim().toLowerCase()) &&
      (!activeType || fileType(doc.source) === activeType),
  );

  return (
    <main className="page documents">
      <div className="documents-inner">
        <h1>Documents</h1>
        <p className="lead">
          {canEdit
            ? "Everything the assistant can answer from. A document is searchable as soon as it's added."
            : "Everything the assistant can answer from. Admins add and remove documents."}
        </p>

        {canEdit && <UploadArea onUpload={onUpload} />}
        {canEdit && uploads.length > 0 && (
          <UploadList uploads={uploads} onRetry={(file) => onUpload([file])} onDismiss={onDismiss} />
        )}

        {documents === undefined && <p className="muted" role="status">Loading documents…</p>}

        {documents === null && (
          <div className="turn-error" role="alert">
            <p>Couldn't load the documents.</p>
            <button className="button" onClick={onReload}>Try again</button>
          </div>
        )}

        {documents?.length === 0 && (
          <p className="empty">
            {canEdit
              ? "No documents yet. Add policies, handbooks or guides above."
              : "No documents yet. Ask an admin to add some."}
          </p>
        )}

        {documents?.length > 0 && (
          <>
            <div className="filters">
              <label>
                <span>Find a document</span>
                <input
                  type="search"
                  value={search}
                  placeholder="File name"
                  onChange={(event) => setSearch(event.target.value)}
                />
              </label>
              <label>
                <span>Type</span>
                <select value={activeType} onChange={(event) => setType(event.target.value)}>
                  <option value="">All types</option>
                  {types.map((name) => <option key={name}>{name}</option>)}
                </select>
              </label>
              <p className="muted" role="status">
                {shown.length === documents.length
                  ? `${documents.length} ${documents.length === 1 ? "document" : "documents"}`
                  : `${shown.length} of ${documents.length} documents`}
              </p>
            </div>

            {shown.length === 0 ? (
              <p className="empty">
                No document matches.{" "}
                <button className="text-button" onClick={() => { setSearch(""); setType(""); }}>
                  Clear the filters
                </button>
              </p>
            ) : (
              <DocumentTable
                documents={shown}
                canEdit={canEdit}
                onPreview={onPreview}
                onRemove={setRemoving}
              />
            )}
          </>
        )}
      </div>

      {removing && (
        <RemoveDialog
          source={removing}
          onRemove={() => onRemove(removing)}
          onClose={() => setRemoving(null)}
        />
      )}
    </main>
  );
}

function DocumentTable({ documents, canEdit, onPreview, onRemove }) {
  return (
    <table className="document-table">
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">Type</th>
          <th scope="col" className="number">Size</th>
          <th scope="col" className="number">Passages</th>
          <th scope="col" className="number">Tables</th>
          <th scope="col">Added</th>
          {canEdit && <th scope="col"><span className="visually-hidden">Actions</span></th>}
        </tr>
      </thead>
      <tbody>
        {documents.map((doc) => (
          <tr key={doc.source}>
            <td className="name">
              <button className="text-button" onClick={() => onPreview(doc.source)}>
                {doc.source}
              </button>
            </td>
            <td data-label="Type">{fileType(doc.source)}</td>
            <td data-label="Size" className="number">{formatBytes(doc.size_bytes)}</td>
            <td data-label="Passages" className="number">{doc.chunks}</td>
            <td data-label="Tables" className="number">{doc.tables || ""}</td>
            <td data-label="Added">{formatDate(doc.uploaded_at)}</td>
            {canEdit && (
              <td className="actions">
                <button
                  className="text-button danger"
                  aria-label={`Remove ${doc.source}`}
                  onClick={() => onRemove(doc.source)}
                >
                  Remove
                </button>
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function UploadArea({ onUpload }) {
  const [dragging, setDragging] = useState(false);
  const input = useRef(null);

  return (
    <div
      className={`dropzone${dragging ? " is-dragging" : ""}`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false);
      }}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        onUpload([...event.dataTransfer.files]);
      }}
    >
      <button className="button primary" onClick={() => input.current.click()}>
        Add documents
      </button>
      <p>or drop text, PDF, Word, Excel or CSV files here</p>
      <input
        ref={input}
        type="file"
        accept=".txt,.pdf,.docx,.csv,.xlsx"
        multiple
        hidden
        onChange={(event) => {
          onUpload([...event.target.files]);
          event.target.value = "";
        }}
      />
    </div>
  );
}

function uploadStatus(item) {
  switch (item.status) {
    case "waiting": return "Waiting";
    case "sending": return `Uploading, ${Math.round(item.progress * 100)}%`;
    case "indexing": return "Indexing";
    case "added":
      return `Added, ${item.chunks} ${item.chunks === 1 ? "passage" : "passages"}`
        + (item.tables ? ` and ${item.tables} ${item.tables === 1 ? "table" : "tables"}` : "");
    case "duplicate": return "Already in your documents";
    default: return item.error;
  }
}

function UploadList({ uploads, onRetry, onDismiss }) {
  return (
    <ul className="uploads" aria-label="Uploads">
      {uploads.map((item) => {
        const active = ["waiting", "sending", "indexing"].includes(item.status);
        return (
          <li key={item.id} className={item.status}>
            <span className="upload-name">{item.file.name}</span>
            <span className="upload-status" role="status">{uploadStatus(item)}</span>
            {item.status === "sending" && (
              <progress value={item.progress} aria-label={`Uploading ${item.file.name}`} />
            )}
            {item.status === "indexing" && (
              <progress aria-label={`Indexing ${item.file.name}`} />
            )}
            <span className="upload-actions">
              {item.status === "failed" && (
                <button className="text-button" onClick={() => onRetry(item.file)}>Try again</button>
              )}
              {!active && (
                <button
                  className="text-button"
                  aria-label={`Dismiss ${item.file.name}`}
                  onClick={() => onDismiss(item.id)}
                >
                  Dismiss
                </button>
              )}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function RemoveDialog({ source, onRemove, onClose }) {
  const dialog = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    dialog.current.showModal();
  }, []);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await onRemove();
      onClose();
    } catch (failure) {
      setError(failure.message);
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="remove-title">
      <h2 id="remove-title">Remove {source}?</h2>
      <p>
        The assistant stops using it right away and the file is deleted from
        the server. Earlier answers keep their quotes. To undo this you'd have
        to add the file again.
      </p>
      {error && <p className="error-text" role="alert">{error}</p>}
      <div className="dialog-actions">
        <button className="button" onClick={onClose} disabled={busy}>Keep it</button>
        <button className="button danger" onClick={confirm} disabled={busy}>
          {busy ? "Removing…" : "Remove document"}
        </button>
      </div>
    </dialog>
  );
}
