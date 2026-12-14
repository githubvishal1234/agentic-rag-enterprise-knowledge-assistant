import { useState } from "react";
import Turn from "../components/Turn.jsx";
import { readableName } from "../text.js";

export default function Assistant({ canAdd, health, documents, turns, busy, onAsk, onRetry, onCite }) {
  const canAsk = Boolean(health?.llm_configured) && documents?.length > 0;

  return (
    <main className="page assistant">
      <section className="conversation" aria-live="polite" aria-label="Conversation">
        <ServerNotice health={health} />

        {turns.length === 0 ? (
          <Welcome canAdd={canAdd} documents={documents} canAsk={canAsk} onAsk={onAsk} />
        ) : (
          turns.map((turn) => (
            <Turn key={turn.id} turn={turn} onRetry={() => onRetry(turn)} onCite={onCite} />
          ))
        )}
      </section>

      <Composer onAsk={onAsk} disabled={busy || !canAsk} />
    </main>
  );
}

function ServerNotice({ health }) {
  if (health === null) {
    return (
      <p className="notice" role="alert">
        Can't reach the server. Start it from the <code>backend</code> folder
        with <code>uvicorn app.main:app</code>, then reload this page.
      </p>
    );
  }

  if (health && !health.llm_configured) {
    return (
      <p className="notice" role="alert">
        Answers are off until the server has an AI model configured. Set{" "}
        <code>ANTHROPIC_API_KEY</code>, or another provider as described in{" "}
        <code>RUNNING.md</code>, and restart the server.
      </p>
    );
  }

  return null;
}

function Welcome({ canAdd, documents, canAsk, onAsk }) {
  return (
    <div className="welcome">
      <h1>What do you need to know?</h1>
      <p className="lead">
        Answers come only from your company's documents, and each one quotes
        the passage behind it so you can check.
      </p>

      {documents?.length === 0 && (
        <p>
          {canAdd ? (
            <>There are no documents yet. <a href="#/documents">Add some</a> to start asking.</>
          ) : (
            "There are no documents yet. Ask your company's admin to add some."
          )}
        </p>
      )}

      {documents?.length > 0 && (
        <ul className="starters" aria-label="Questions to start with">
          {documents.slice(0, 4).map(({ source, tables }) => {
            const question = tables > 0
              ? `What are the totals in ${source}?`
              : `What are the main points of the ${readableName(source)} document?`;
            return (
              <li key={source}>
                <button onClick={() => onAsk(question)} disabled={!canAsk}>{question}</button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function Composer({ onAsk, disabled }) {
  const [text, setText] = useState("");

  function submit(event) {
    event.preventDefault();
    const question = text.trim();
    if (!question || disabled) return;
    onAsk(question);
    setText("");
  }

  return (
    <form className="composer" onSubmit={submit}>
      <div className="composer-inner">
        <label htmlFor="question" className="visually-hidden">Your question</label>
        <textarea
          id="question"
          rows={1}
          value={text}
          placeholder="Ask about your documents"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              submit(event);
            }
          }}
        />
        <button className="button primary" type="submit" disabled={disabled || !text.trim()}>
          Ask
        </button>
      </div>
    </form>
  );
}
