import { useEffect, useRef, useState } from "react";
import { request } from "../api.js";
import { withoutOverlap } from "../text.js";

// A document's full text beside the page, opened at the cited passage.
export default function SourcePreview({ source, chunkId, onClose, onExpired }) {
  const [chunks, setChunks] = useState(null);
  const [error, setError] = useState(null);
  const panel = useRef(null);
  const cited = useRef(null);
  const close = useRef(onClose);

  useEffect(() => {
    close.current = onClose;
  });

  useEffect(() => {
    let current = true;

    request(`/documents/${encodeURIComponent(source)}/chunks`)
      .then((loaded) => current && setChunks(loaded))
      .catch((failure) => {
        if (!current) return;
        if (failure.status === 401) onExpired();
        else setError(failure.status === 404
          ? "This document has been removed since the answer was written."
          : failure.message);
      });

    return () => {
      current = false;
    };
    // The panel is remounted for each document.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keyboard users land in the panel, and return to the marker on close.
  useEffect(() => {
    const opener = document.activeElement;
    panel.current.focus();

    const onKey = (event) => {
      if (event.key === "Escape" && !document.querySelector("dialog[open]")) close.current();
    };
    window.addEventListener("keydown", onKey);

    return () => {
      window.removeEventListener("keydown", onKey);
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  useEffect(() => {
    cited.current?.scrollIntoView({ block: "center" });
  }, [chunks, chunkId]);

  return (
    <aside className="preview" ref={panel} tabIndex={-1} aria-label={`Source: ${source}`}>
      <div className="preview-head">
        <div>
          <h2>{source}</h2>
          {chunks && (
            <p>
              {chunkId == null
                ? `${chunks.length} ${chunks.length === 1 ? "passage" : "passages"}`
                : `Cited passage ${chunkId + 1} of ${chunks.length}`}
            </p>
          )}
        </div>
        <button className="button" onClick={onClose}>Close</button>
      </div>

      <div className="preview-body">
        {error && <p role="alert" className="error-text">{error}</p>}
        {!chunks && !error && <p className="muted" role="status">Opening the document…</p>}

        {chunks && withoutOverlap(chunks, chunkId).map((chunk, index) => {
          const isCited = chunk.chunk_id === chunkId;
          const newPage = chunk.page && chunk.page !== chunks[index - 1]?.page;

          return (
            <div key={chunk.chunk_id}>
              {chunk.sheet && chunk.sheet !== chunks[index - 1]?.sheet && (
                <p className="page-label">{chunk.sheet}</p>
              )}
              {newPage && <p className="page-label">Page {chunk.page}</p>}
              <div className="passage" ref={isCited ? cited : undefined}>
                {chunk.text.split(/\n\s*\n/).map((paragraph, i) => (
                  <p key={i}>{isCited ? <mark>{paragraph.trim()}</mark> : paragraph.trim()}</p>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </aside>
  );
}
