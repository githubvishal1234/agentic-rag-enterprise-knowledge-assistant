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
      </div>
    </main>
  );
}
