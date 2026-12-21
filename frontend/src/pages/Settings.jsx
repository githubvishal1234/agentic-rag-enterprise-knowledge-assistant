import { useState } from "react";
import { request } from "../api.js";
import Loading from "../components/Loading.jsx";
import { ROLE_ACCESS, ROLE_NAMES } from "../roles.js";
import { useLoaded } from "../useLoaded.js";

export default function Settings({ brand, owner, company, onDeleted, onBrandChange, onExpired, onClearHistory, hasHistory }) {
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

        {brand && <Branding brand={brand} onChange={onBrandChange} onExpired={onExpired} />}

        {brand && data && <Retention days={data.retention_days} onExpired={onExpired} />}

        <ChangePassword onExpired={onExpired} />

        {owner && <CompanyData company={company} onDeleted={onDeleted} />}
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

// The company's name, colour and logo. Admins and owners only.
function Branding({ brand, onChange, onExpired }) {
  const [company, setCompany] = useState(brand.company ?? "");
  const [accent, setAccent] = useState(brand.accent ?? "#0f6b6b");
  const [message, setMessage] = useState(null);

  async function send(path, options, change) {
    setMessage(null);
    try {
      const result = await request(path, options);
      onChange(change(result));
      setMessage({ ok: true, text: "Saved." });
    } catch (failure) {
      if (failure.status === 401) return onExpired();
      setMessage({ ok: false, text: failure.message });
    }
  }

  const save = (event) => {
    event.preventDefault();
    send("/branding", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ company, accent }),
    }, (result) => ({ name: result.company, company: result.company, accent: result.accent }));
  };

  const upload = (event) => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    const form = new FormData();
    form.append("file", file, file.name);
    send("/branding/logo", { method: "PUT", body: form },
      () => ({ has_logo: true, logoVersion: Date.now() }));
  };

  return (
    <section className="branding" aria-labelledby="branding-heading">
      <h2 id="branding-heading">Branding</h2>
      <p className="muted">How the assistant looks to everyone in your company.</p>
      <form className="password-form" onSubmit={save}>
        <label htmlFor="company-name">Company name</label>
        <input id="company-name" required maxLength={200} value={company}
          onChange={(event) => setCompany(event.target.value)} />
        <label htmlFor="accent">Colour for buttons and links</label>
        <div className="colour-row">
          <input id="accent" type="color" value={accent} onChange={(event) => setAccent(event.target.value)} />
          <code>{accent}</code>
          <button type="button" className="text-button" onClick={() => setAccent("#0f6b6b")}>Default</button>
        </div>
        <button className="button" type="submit">Save branding</button>
      </form>

      <div className="logo-row">
        <p className="label">Logo</p>
        {brand.has_logo && <img className="logo-preview" src={`/branding/logo?v=${brand.logoVersion ?? 0}`} alt="Current logo" />}
        <label className="button">
          {brand.has_logo ? "Replace logo" : "Upload logo"}
          <input className="visually-hidden" type="file" accept="image/png,image/jpeg" onChange={upload} />
        </label>
        {brand.has_logo && (
          <button className="text-button danger" onClick={() =>
            send("/branding/logo", { method: "DELETE" }, () => ({ has_logo: false }))}>
            Remove logo
          </button>
        )}
        <p className="muted hint">PNG or JPEG, under 512 KB. Shown beside your company's name.</p>
      </div>
      {message && <p className={message.ok ? "muted" : "error-text"} role="status">{message.text}</p>}
    </section>
  );
}

// Owners: take everything away, or delete everything.
function CompanyData({ company, onDeleted }) {
  const [typed, setTyped] = useState("");
  const [problem, setProblem] = useState(null);

  async function remove(event) {
    event.preventDefault();
    setProblem(null);
    try {
      await request("/account/company", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ company: typed }),
      });
      onDeleted();
    } catch (failure) {
      setProblem(failure.message);
    }
  }

  return (
    <section className="branding" aria-labelledby="data-heading">
      <h2 id="data-heading">Your company's data</h2>
      <p className="muted">
        Download every document, the people and groups, all conversations and the question
        log as one zip file.
      </p>
      <a className="button" href="/account/export" download>Download all data</a>

      <form className="password-form danger-zone" onSubmit={remove}>
        <h3>Delete the company</h3>
        <p className="muted">
          Deletes {company}'s documents, conversations, logs, people and groups for good, and
          signs everyone out. Download the data first if you may need it.
        </p>
        <label htmlFor="confirm-company">Type {company} to confirm</label>
        <input id="confirm-company" autoComplete="off" value={typed} onChange={(event) => setTyped(event.target.value)} />
        {problem && <p className="error-text" role="alert">{problem}</p>}
        <button className="button danger" type="submit" disabled={typed !== company}>Delete {company}</button>
      </form>
    </section>
  );
}

const KEEP = [[null, "Until deleted"], [30, "30 days"], [90, "90 days"], [180, "6 months"], [365, "1 year"]];

// Admins: how long conversations and the question log are kept.
function Retention({ days, onExpired }) {
  const [value, setValue] = useState(days ?? "");
  const [message, setMessage] = useState(null);

  async function save(event) {
    event.preventDefault();
    setMessage(null);
    try {
      const result = await request("/account/retention", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ days: value === "" ? null : Number(value) }),
      });
      setMessage({
        ok: true,
        text: result.deleted ? `Saved. ${result.deleted} older conversations were deleted.` : "Saved.",
      });
    } catch (failure) {
      if (failure.status === 401) return onExpired();
      setMessage({ ok: false, text: failure.message });
    }
  }

  return (
    <form className="password-form branding" onSubmit={save}>
      <h2>Keep conversations</h2>
      <p className="muted">
        Conversations, the questions in the Admin log, and their ratings are deleted once
        their last question is older than this. The history of changes is kept.
      </p>
      <label htmlFor="keep">Keep for</label>
      <select id="keep" value={value} onChange={(event) => setValue(event.target.value)}>
        {KEEP.map(([n, label]) => <option key={label} value={n ?? ""}>{label}</option>)}
      </select>
      {message && <p className={message.ok ? "muted" : "error-text"} role="status">{message.text}</p>}
      <button className="button" type="submit">Save</button>
    </form>
  );
}
