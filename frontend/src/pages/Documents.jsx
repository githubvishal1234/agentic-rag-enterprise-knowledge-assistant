import { useEffect, useRef, useState } from "react";
import { request } from "../api.js";
import { useLoaded } from "../useLoaded.js";
import { fileType, formatBytes, formatDate } from "../text.js";
import { filesFromDrop, SUPPORTED, summarize } from "../uploads.js";

export default function Documents({
  documents, uploads, canEdit, onUpload, onClearFinished, onRemove, onReload, onPreview,
}) {
  const [search, setSearch] = useState("");
  const [type, setType] = useState("");
  const [removing, setRemoving] = useState(null);
  const [sharing, setSharing] = useState(null);
  // Groups, for admins: who can read each document.
  const groups = useLoaded(canEdit ? "/groups" : null, () => {});
  // Who can read what's added next: "" for everyone, or a group's id.
  const [uploadGroup, setUploadGroup] = useState("");
  const send = (files) => onUpload(files, uploadGroup ? [uploadGroup] : []);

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

        {canEdit && (
          <UploadArea
            onUpload={send}
            groups={groups.data ?? []}
            group={uploadGroup}
            onGroup={setUploadGroup}
          />
        )}
        {canEdit && uploads.length > 0 && (
          <UploadList uploads={uploads} onRetry={send} onClearFinished={onClearFinished} />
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
                groups={groups.data ?? []}
                onShare={setSharing}
                onPreview={onPreview}
                onRemove={setRemoving}
              />
            )}
          </>
        )}
      </div>

      {sharing && (
        <AccessDialog
          document={sharing}
          groups={groups.data ?? []}
          onSaved={onReload}
          onClose={() => setSharing(null)}
        />
      )}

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

function readers(doc, groups) {
  if (!doc.groups?.length) return "Everyone";
  const names = groups.filter((group) => doc.groups.includes(group.id)).map((group) => group.name);
  return names.length ? names.join(", ") : "Some groups";
}

function DocumentTable({ documents, canEdit, groups, onShare, onPreview, onRemove }) {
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
          {canEdit && <th scope="col">Who can read</th>}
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
              <td data-label="Who can read">
                <button
                  className="text-button"
                  aria-label={`Who can read ${doc.source}: ${readers(doc, groups)}. Change`}
                  onClick={() => onShare(doc)}
                >
                  {readers(doc, groups)}
                </button>
              </td>
            )}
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

function UploadArea({ onUpload, groups, group, onGroup }) {
  const [dragging, setDragging] = useState(false);
  const files = useRef(null);
  const folder = useRef(null);

  const picked = (event) => {
    onUpload([...event.target.files].filter((file) => !file.name.startsWith(".")));
    event.target.value = "";
  };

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
      onDrop={async (event) => {
        event.preventDefault();
        setDragging(false);
        onUpload(await filesFromDrop(event.dataTransfer));
      }}
    >
      <button className="button primary" onClick={() => files.current.click()}>
        Add documents
      </button>
      <button className="button" onClick={() => folder.current.click()}>
        Add a folder
      </button>
      <p>
        or drop files or folders here. Text, PDF, Word, Excel, CSV, or a .zip
        of them; up to 50 MB each.
      </p>
      <input ref={files} type="file" accept={SUPPORTED.join(",")} multiple hidden onChange={picked} />
      <input ref={folder} type="file" webkitdirectory="" hidden onChange={picked} />
      {groups.length > 0 && (
        <label className="upload-access">
          <span>Who can read what you add</span>
          <select value={group} onChange={(event) => onGroup(event.target.value)}>
            <option value="">Everyone in the company</option>
            {groups.map((g) => <option key={g.id} value={g.id}>Only {g.name} (and admins)</option>)}
          </select>
        </label>
      )}
    </div>
  );
}

const STATUS = {
  sending: "Sending",
  waiting: "Waiting",
  reading: "Reading",
  duplicate: "Already in your documents",
};

function fileStatus(file) {
  if (file.status === "added") {
    return `Added, ${file.chunks} ${file.chunks === 1 ? "passage" : "passages"}`
      + (file.tables ? ` and ${file.tables} ${file.tables === 1 ? "table" : "tables"}` : "");
  }
  if (file.status === "unpacked") return `Unpacked: ${file.detail}`;
  if (file.status === "duplicate") return STATUS.duplicate;
  return file.error ?? STATUS[file.status];
}

function UploadList({ uploads, onRetry, onClearFinished }) {
  const { counts, total, finished, busy } = summarize(uploads);
  const files = uploads.flatMap((group) => group.files.map((file) => ({ ...file, group })));
  const sending = uploads.filter((group) => group.progress !== undefined);
  // Failures and files still in progress are listed; the rest fold away.
  const shown = (file) => !["added", "unpacked", "duplicate"].includes(file.status);
  const added = files.filter((file) => file.status === "added" || file.status === "unpacked");
  const duplicates = files.filter((file) => file.status === "duplicate");
  const retryable = files
    .filter((file) => file.status === "failed" && file.group.originals[file.name])
    .map((file) => file.group.originals[file.name]);

  const parts = [
    counts.added && `${counts.added} added`,
    counts.duplicate && `${counts.duplicate} already there`,
    counts.failed && `${counts.failed} failed`,
    busy && `${total - finished} to go`,
  ].filter(Boolean);

  return (
    <section className="uploads" aria-label="Uploads">
      <div className="uploads-head">
        <p role="status">
          <strong>{busy ? `Adding ${total} ${total === 1 ? "file" : "files"}` : "Done"}</strong>
          {parts.length > 0 && `: ${parts.join(", ")}`}
          {sending.length > 0 && `. Sending, ${Math.round(
            (sending.reduce((sum, group) => sum + group.progress, 0) / sending.length) * 100,
          )}%`}
        </p>
        <span className="upload-actions">
          {retryable.length > 0 && !busy && (
            <button className="text-button" onClick={() => onRetry(retryable)}>
              Try the failed {retryable.length === 1 ? "one" : retryable.length} again
            </button>
          )}
          {finished > 0 && <button className="text-button" onClick={onClearFinished}>Clear finished</button>}
        </span>
      </div>
      {busy && <progress value={finished} max={total} aria-label="Files finished" />}

      <ul>
        {files.filter(shown).map((file, index) => (
          <UploadItem key={`${file.name}-${index}`} file={file} />
        ))}
      </ul>

      {duplicates.length > 0 && (
        <details>
          <summary>Show what was already there ({duplicates.length})</summary>
          <ul>
            {duplicates.map((file, index) => <UploadItem key={`${file.name}-${index}`} file={file} />)}
          </ul>
        </details>
      )}
      {added.length > 0 && (
        <details>
          <summary>Show what was added ({counts.added})</summary>
          <ul>
            {added.map((file, index) => <UploadItem key={`${file.name}-${index}`} file={file} />)}
          </ul>
        </details>
      )}
      {busy && (
        <p className="muted">
          You can keep working: files are read in the background, and each
          becomes searchable as soon as it's added.
        </p>
      )}
    </section>
  );
}

function UploadItem({ file }) {
  return (
    <li className={file.status}>
      <span className="upload-name">
        {file.name}
        {file.inside && <span className="muted"> in {file.inside}</span>}
      </span>
      <span className="upload-status">{fileStatus(file)}</span>
    </li>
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

function AccessDialog({ document: doc, groups, onSaved, onClose }) {
  const dialog = useRef(null);
  const [chosen, setChosen] = useState(doc.groups ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    dialog.current.showModal();
  }, []);

  const toggle = (id) =>
    setChosen((current) => (current.includes(id) ? current.filter((g) => g !== id) : [...current, id]));

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await request(`/documents/${encodeURIComponent(doc.source)}/access`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ group_ids: chosen }),
      });
      await onSaved();
      onClose();
    } catch (failure) {
      setError(failure.message);
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="access-title">
      <h2 id="access-title">Who can read {doc.source}?</h2>
      <p>
        Admins and owners can always read every document. Choose groups to keep it from
        everyone else; choose none to let everyone in the company read it.
      </p>
      {groups.length === 0 ? (
        <p className="muted">There are no groups yet. Create them on the <a href="#/team">Team</a> page.</p>
      ) : (
        <fieldset className="group-choices">
          <legend>Only these groups</legend>
          {groups.map((group) => (
            <label key={group.id}>
              <input type="checkbox" checked={chosen.includes(group.id)} onChange={() => toggle(group.id)} />
              {group.name}
            </label>
          ))}
        </fieldset>
      )}
      <p className="muted" role="status">
        {chosen.length ? "Only admins and the chosen groups will see it." : "Everyone in the company will see it."}
      </p>
      {error && <p className="error-text" role="alert">{error}</p>}
      <div className="dialog-actions">
        <button className="button" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="button primary" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save"}</button>
      </div>
    </dialog>
  );
}
