import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import Feedback from "./Feedback.jsx";
import Workings from "./Workings.jsx";
import { copyText, describeTools, withMarkers, withoutCitationKeys } from "../text.js";

const plugins = [remarkGfm];

export default function Turn({ turn, onRetry, onCite }) {
  const ref = useRef(null);

  useEffect(() => {
    ref.current.scrollIntoView({ block: "start" });
  }, [turn.status]);

  return (
    <article className="turn" ref={ref} aria-busy={turn.status === "pending"}>
      <h2 className="question">{turn.question}</h2>

      {turn.status === "pending" && <PendingAnswer turn={turn} />}

      {turn.status === "error" && (
        <div className="turn-error" role="alert">
          <p>Couldn't get an answer. {turn.error}</p>
          <button className="button" onClick={onRetry}>Try again</button>
        </div>
      )}

      {turn.status === "done" && <Answer result={turn.result} onCite={onCite} />}
    </article>
  );
}

// What the agent has done so far: its searches, then the answer as it's
// written. Citations appear once the answer is complete.
function PendingAnswer({ turn }) {
  const calls = turn.tools ?? [];
  const done = describeTools(calls);

  return (
    <>
      {done && <p className="activity">{done}</p>}

      {turn.streamText ? (
        <div className="answer streaming">
          <ReactMarkdown remarkPlugins={plugins}>{withoutCitationKeys(turn.streamText)}</ReactMarkdown>
        </div>
      ) : (
        <p className="pending" role="status">
          <span>{calls.length ? "Reading what it found" : "Searching the documents"}</span>
        </p>
      )}
    </>
  );
}

function Answer({ result, onCite }) {
  const [active, setActive] = useState(null);
  const { citations } = result;
  const done = describeTools(result.tool_calls);

  // Stable across renders: a new component type would remount the markers on
  // every hover and drop keyboard focus.
  const components = useMemo(() => ({
    // Wide tables scroll on their own instead of the page.
    table({ children }) {
      return <div className="table-scroll" tabIndex={0}><table>{children}</table></div>;
    },
    a({ href, children }) {
      if (!href?.startsWith("#cite-")) {
        return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
      }

      const index = Number(href.slice(6)) - 1;
      return (
        <sup>
          <a
            href={href}
            className="marker"
            aria-label={`Source ${index + 1}: open ${citations[index].source}`}
            onClick={(event) => {
              event.preventDefault();
              onCite(citations[index]);
            }}
            onMouseEnter={() => setActive(index)}
            onMouseLeave={() => setActive(null)}
            onFocus={() => setActive(index)}
            onBlur={() => setActive(null)}
          >
            {index + 1}
          </a>
        </sup>
      );
    },
  }), [citations, onCite]);

  return (
    <>
      {done && <p className="activity">{done}</p>}

      <div className={`answer-layout${citations.length ? " has-sources" : ""}`}>
        <div>
          <div className="answer">
            <ReactMarkdown remarkPlugins={plugins} components={components}>
              {withMarkers(result.segments)}
            </ReactMarkdown>
          </div>
          {result.looked_at?.length > 0 && (
            <p className="unsourced">
              This answer doesn't point to a passage, so check it before you rely on it.
              The assistant had looked at{" "}
              {result.looked_at.map((document, index) => (
                <span key={document.source}>
                  {index > 0 && ", "}
                  <button className="text-button" onClick={() => onCite(document)}>{document.source}</button>
                </span>
              ))}.
            </p>
          )}
          {result.unchecked_figures?.length > 0 && (
            <p className="unsourced">
              {result.unchecked_figures.length === 1 ? "This figure wasn't" : "These figures weren't"} found
              in anything the assistant looked up: <strong>{result.unchecked_figures.join(", ")}</strong>.
              It may have worked {result.unchecked_figures.length === 1 ? "it" : "them"} out itself or made a
              mistake, so check before you rely on {result.unchecked_figures.length === 1 ? "it" : "them"}.
            </p>
          )}
          {result.workings?.length > 0 && <Workings workings={result.workings} />}
          <div className="answer-actions">
            <CopyButton result={result} />
            {result.rateable && <Feedback result={result} />}
          </div>
        </div>

        {citations.length > 0 && (
          <ol className="sources" aria-label="Sources">
            {citations.map((citation, index) => (
              <li key={index} className={`source${active === index ? " is-active" : ""}`}>
                <span className="source-number" aria-hidden="true">{index + 1}</span>
                <div>
                  <p className="source-quote"><mark>{citation.cited_text.trim().replace(/\s*\n\s*/g, "\n")}</mark></p>
                  <button className="source-link" onClick={() => onCite(citation)}>
                    {citation.source}{citation.page ? `, page ${citation.page}` : ""}
                  </button>
                </div>
              </li>
            ))}
          </ol>
        )}
      </div>
    </>
  );
}

function CopyButton({ result }) {
  const [label, setLabel] = useState("Copy answer");

  async function copy() {
    try {
      await navigator.clipboard.writeText(copyText(result));
      setLabel("Copied with sources");
    } catch {
      setLabel("Copying isn't allowed here");
    }
    setTimeout(() => setLabel("Copy answer"), 2000);
  }

  return (
    <button className="copy-button" onClick={copy} aria-live="polite">{label}</button>
  );
}
