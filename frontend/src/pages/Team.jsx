import { useState } from "react";
import { request } from "../api.js";
import Loading from "../components/Loading.jsx";
import { ROLE_NAMES } from "../roles.js";
import { useLoaded } from "../useLoaded.js";

const day = (seconds) =>
  new Date(seconds * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body && JSON.stringify(body),
});

// People in the company, invitations, and roles. Admins and owners only.
export default function Team({ me, onExpired }) {
  const { data, error, reload } = useLoaded("/team", onExpired);
  const [problem, setProblem] = useState(null);
  const [link, setLink] = useState(null);
  const [inviteRole, setInviteRole] = useState("member");
  const [copied, setCopied] = useState(false);

  async function act(path, options) {
    setProblem(null);
    try {
      const result = await request(path, options);
      reload();
      return result;
    } catch (failure) {
      if (failure.status === 401) onExpired();
      else setProblem(failure.message);
      return null;
    }
  }

  async function invite() {
    const created = await act("/team/invites", json("POST", { role: inviteRole }));
    if (created) {
      setLink(`${window.location.origin}${created.path}`);
      setCopied(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  // Only owners can make or change owners; nobody changes their own role here.
  const canChange = (person) =>
    person.id !== me.id && (me.role === "owner" || person.role !== "owner");
  const roleChoices = me.role === "owner" ? ["owner", "admin", "member"] : ["admin", "member"];

  return (
    <main className="page documents">
      <div className="documents-inner">
        <h1>Team</h1>
        <p className="lead">
          Invite colleagues and choose what they can do. Members ask questions; admins also
          manage documents and people; owners also manage owners.
        </p>

        <section className="team-invite" aria-labelledby="invite-heading">
          <h2 id="invite-heading">Invite someone</h2>
          <div className="filters">
            <label>
              <span>As</span>
              <select value={inviteRole} onChange={(event) => setInviteRole(event.target.value)}>
                <option value="member">Member</option>
                <option value="admin">Admin</option>
              </select>
            </label>
            <button className="button primary" onClick={invite}>Create invite link</button>
          </div>
          {link && (
            <div className="invite-link">
              <p className="muted">
                Send this link to the person you're inviting. It works once, for 7 days, and
                isn't shown again.
              </p>
              <div className="invite-link-row">
                <input readOnly value={link} aria-label="Invite link" onFocus={(event) => event.target.select()} />
                <button className="button" onClick={copy}>{copied ? "Copied" : "Copy"}</button>
              </div>
            </div>
          )}
        </section>

        {problem && <p className="error-text" role="alert">{problem}</p>}

        {!data ? (
          <Loading error={error} reload={reload} />
        ) : (
          <>
            <h2>People</h2>
            <ul className="log">
              {data.users.map((person) => (
                <li key={person.id}>
                  <p className="log-title">
                    {person.name}
                    {person.id === me.id && <span className="muted"> (you)</span>}
                  </p>
                  <p className="log-meta">
                    <span>{person.email}</span>
                    <span>Joined {day(person.created)}</span>
                  </p>
                  {canChange(person) ? (
                    <div className="team-actions">
                      <label>
                        <span className="visually-hidden">Role of {person.name}</span>
                        <select
                          value={person.role}
                          onChange={(event) =>
                            act(`/team/users/${person.id}`, json("PATCH", { role: event.target.value }))}
                        >
                          {roleChoices.map((role) => <option key={role} value={role}>{ROLE_NAMES[role]}</option>)}
                        </select>
                      </label>
                      <button
                        className="text-button danger"
                        onClick={() => window.confirm(`Remove ${person.name}? They'll be signed out at once.`)
                          && act(`/team/users/${person.id}`, json("DELETE"))}
                      >
                        Remove
                      </button>
                    </div>
                  ) : (
                    <p className="log-meta"><span>{ROLE_NAMES[person.role]}</span></p>
                  )}
                </li>
              ))}
            </ul>

            <h2>Invitations not yet used</h2>
            {data.invites.length === 0 ? (
              <p className="empty">None.</p>
            ) : (
              <ul className="log">
                {data.invites.map((pending) => (
                  <li key={pending.id}>
                    <p className="log-title">{ROLE_NAMES[pending.role]}</p>
                    <p className="log-meta">
                      <span>Created {day(pending.created)}</span>
                      <span>Expires {day(pending.expires)}</span>
                    </p>
                    <button className="text-button danger" onClick={() => act(`/team/invites/${pending.id}`, json("DELETE"))}>
                      Withdraw
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </main>
  );
}
