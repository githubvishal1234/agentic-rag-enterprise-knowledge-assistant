import { useState } from "react";
import { request } from "../api.js";
import Loading from "../components/Loading.jsx";
import { ROLE_ACCESS, ROLE_NAMES } from "../roles.js";
import { useLoaded } from "../useLoaded.js";

export default function Settings({ onExpired, onClearHistory, hasHistory }) {
  const { data, error, reload } = useLoaded("/settings", onExpired);

  return (
    <main className="page documents">
      <div className="documents-inner">
        <h1>Settings</h1>
        <p className="lead">
          Your account and how this server is set up. The AI model is chosen in the
          server's <code>.env</code> file, so its key never passes through the browser.
        </p>

        {data ? (
          <dl className="settings">
            <dt>AI model</dt>
            <dd>{data.llm_configured ? data.model : "Not configured, so answers are off"}</dd>
            <dt>Provider</dt>
            <dd>{data.provider === "anthropic" ? "Anthropic" : "OpenAI-compatible"}</dd>
            <dt>Company</dt>
            <dd>{data.workspace}</dd>
            <dt>Your access</dt>
            <dd>{ROLE_NAMES[data.role]}: {ROLE_ACCESS[data.role]}</dd>
            <dt>What is recorded</dt>
            <dd>Each question, its timing and token use, and answer ratings. Admins can see them.</dd>
            <dt>Recent conversations</dt>
            <dd>
              The list is kept in this browser.{" "}
              {hasHistory
                ? <button className="text-button" onClick={onClearHistory}>Clear the list</button>
                : "It's empty."}
            </dd>
          </dl>
        ) : (
          <Loading error={error} reload={reload} />
        )}

        <ChangePassword onExpired={onExpired} />
      </div>
    </main>
  );
}

function ChangePassword({ onExpired }) {
  const [fields, setFields] = useState({ current: "", new: "" });
  const [message, setMessage] = useState(null);

  async function submit(event) {
    event.preventDefault();
    try {
      await request("/account/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(fields),
      });
      setFields({ current: "", new: "" });
      setMessage({ ok: true, text: "Your password has been changed." });
    } catch (failure) {
      if (failure.status === 401) return onExpired();
      setMessage({ ok: false, text: failure.message });
    }
  }

  return (
    <form className="password-form" onSubmit={submit}>
      <h2>Change your password</h2>
      <label htmlFor="current-password">Current password</label>
      <input id="current-password" type="password" autoComplete="current-password" required
        value={fields.current} onChange={(event) => setFields({ ...fields, current: event.target.value })} />
      <label htmlFor="new-password">New password (at least 10 characters)</label>
      <input id="new-password" type="password" autoComplete="new-password" required
        value={fields.new} onChange={(event) => setFields({ ...fields, new: event.target.value })} />
      {message && <p className={message.ok ? "muted" : "error-text"} role="status">{message.text}</p>}
      <button className="button" type="submit">Change password</button>
    </form>
  );
}
