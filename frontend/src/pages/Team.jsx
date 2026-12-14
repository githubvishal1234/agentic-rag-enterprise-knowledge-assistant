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
export default function Team({ me, emailEnabled, onExpired }) {
  const { data, error, reload } = useLoaded("/team", onExpired);
  const [problem, setProblem] = useState(null);
  const [link, setLink] = useState(null);
  const [inviteRole, setInviteRole] = useState("member");
  const [inviteEmail, setInviteEmail] = useState("");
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
    const created = await act("/team/invites", json("POST", { role: inviteRole, email: inviteEmail || null }));
    if (created) {
      setLink({
        url: `${window.location.origin}${created.path}`, kind: "invite",
        emailedTo: created.emailed ? inviteEmail : null,
      });
      setInviteEmail("");
      setCopied(false);
    }
  }

  async function reset(person) {
    const created = await act(`/team/users/${person.id}/reset`, json("POST"));
    if (created) {
      setLink({
        url: `${window.location.origin}${created.path}`, kind: "reset", name: person.name,
        emailedTo: created.emailed ? person.email : null,
      });
      setCopied(false);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(link.url);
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
            {emailEnabled && (
              <label>
                <span>Email it to (optional)</span>
                <input type="email" value={inviteEmail} placeholder="name@company.com"
                  onChange={(event) => setInviteEmail(event.target.value)} />
              </label>
            )}
            <button className="button primary" onClick={invite}>Create invite link</button>
          </div>
          {link && (
            <div className="invite-link">
              <p className="muted" role="status">
                {link.emailedTo && <strong>Emailed to {link.emailedTo}. </strong>}
                {link.kind === "invite"
                  ? "Send this link to the person you're inviting. It works once, for 7 days, and isn't shown again."
                  : `Send this link to ${link.name} to set a new password. It works once, for 24 hours, and isn't shown again.`}
              </p>
              <div className="invite-link-row">
                <input
                  readOnly
                  value={link.url}
                  aria-label={link.kind === "invite" ? "Invite link" : "Password reset link"}
                  onFocus={(event) => event.target.select()}
                />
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
                      <button className="text-button" onClick={() => reset(person)}>
                        Password reset link
                      </button>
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

            <Groups people={data.users} onExpired={onExpired} />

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

// Groups decide who can read documents limited to them (on the Documents page).
function Groups({ people, onExpired }) {
  const { data: groups, error, reload } = useLoaded("/groups", onExpired);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState(null);

  async function act(path, options) {
    setProblem(null);
    try {
      await request(path, options);
      reload();
      return true;
    } catch (failure) {
      if (failure.status === 401) onExpired();
      else setProblem(failure.message);
      return false;
    }
  }

  async function create(event) {
    event.preventDefault();
    if (await act("/groups", json("POST", { name }))) setName("");
  }

  const toggle = (group, userId) => {
    const members = group.members.includes(userId)
      ? group.members.filter((id) => id !== userId)
      : [...group.members, userId];
    act(`/groups/${group.id}/members`, json("PUT", { user_ids: members }));
  };

  return (
    <section aria-labelledby="groups-heading">
      <h2 id="groups-heading">Groups</h2>
      <p className="muted">
        Put people in groups such as HR or Finance, then choose on the Documents page which
        groups can read a document. Documents not limited to a group are open to everyone.
      </p>
      <form className="filters" onSubmit={create}>
        <label>
          <span>New group</span>
          <input value={name} maxLength={80} placeholder="e.g. HR" onChange={(event) => setName(event.target.value)} />
        </label>
        <button className="button" type="submit" disabled={!name.trim()}>Create group</button>
      </form>
      {problem && <p className="error-text" role="alert">{problem}</p>}

      {!groups ? (
        <Loading error={error} reload={reload} />
      ) : groups.length === 0 ? (
        <p className="empty">No groups yet.</p>
      ) : (
        <ul className="log">
          {groups.map((group) => (
            <li key={group.id}>
              <p className="log-title">{group.name}</p>
              <p className="log-meta">
                <span>{group.members.length} {group.members.length === 1 ? "person" : "people"}</span>
                <span>
                  {group.documents.length
                    ? `Can read ${group.documents.length} limited ${group.documents.length === 1 ? "document" : "documents"}`
                    : "No limited documents yet"}
                </span>
              </p>
              <fieldset className="group-choices">
                <legend>Members of {group.name}</legend>
                {people.map((person) => (
                  <label key={person.id}>
                    <input
                      type="checkbox"
                      checked={group.members.includes(person.id)}
                      onChange={() => toggle(group, person.id)}
                    />
                    {person.name}
                  </label>
                ))}
              </fieldset>
              <button
                className="text-button danger"
                onClick={() => window.confirm(`Delete the group ${group.name}?`)
                  && act(`/groups/${group.id}`, json("DELETE"))}
              >
                Delete group
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
