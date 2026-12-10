import Loading from "../components/Loading.jsx";
import { useLoaded } from "../useLoaded.js";

export default function Settings({ onExpired, onClearHistory, hasHistory }) {
  const { data, error, reload } = useLoaded("/settings", onExpired);

  return (
    <main className="page documents">
      <div className="documents-inner">
        <h1>Settings</h1>
        <p className="lead">
          How this server is set up. It's changed in the server's <code>.env</code> file,
          so keys and passwords never pass through the browser.
        </p>

        {data ? (
          <dl className="settings">
            <dt>AI model</dt>
            <dd>{data.llm_configured ? data.model : "Not configured, so answers are off"}</dd>
            <dt>Provider</dt>
            <dd>{data.provider === "anthropic" ? "Anthropic" : "OpenAI-compatible"}</dd>
            <dt>Sign-in</dt>
            <dd>
              {data.auth_required
                ? `On, for ${data.roles_with_password.map((r) => (r === "admin" ? "admins" : "employees")).join(" and ")}`
                : "Off. Anyone who can open this site acts as an admin."}
            </dd>
            <dt>Your access</dt>
            <dd>{data.role === "admin" ? "Admin: can add and remove documents" : "Employee: can ask and read"}</dd>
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
