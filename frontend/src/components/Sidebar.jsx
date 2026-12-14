import { isAdmin, ROLE_NAMES } from "../roles.js";

// The company's logo and name when it has a logo; otherwise the product's
// mark (two lines of text, one highlighted: what every answer does) and name.
export function Brand({ name, logo = null }) {
  return (
    <span className="brand">
      {logo ? (
        <img className="brand-logo" src={logo} alt="" />
      ) : (
        <svg className="brand-mark" viewBox="0 0 28 28" aria-hidden="true">
          <rect x="1" y="11" width="22" height="9" fill="var(--highlight)" />
          <path d="M4 5.5h20M4 24.5h11" stroke="currentColor" strokeWidth="2.5" />
          <path d="M4 15.5h16" stroke="var(--ink)" strokeWidth="2.5" />
        </svg>
      )}
      <span>{name}</span>
    </span>
  );
}

export default function Sidebar({
  page, user, company, brand, operator, documentCount, history, currentThread, busy, onOpen, onNew, onSignOut,
}) {
  const conversations = (
    <ul className="history-list">
      {history.map((item) => (
        <li key={item.id}>
          <button
            className="history-item"
            title={item.title}
            aria-current={page === "assistant" && item.id === currentThread ? "true" : undefined}
            disabled={busy}
            onClick={(event) => {
              event.currentTarget.closest("details")?.removeAttribute("open");
              onOpen(item.id);
            }}
          >
            {item.title}
          </button>
        </li>
      ))}
    </ul>
  );

  return (
    <header className="sidebar">
      <Brand
        name={brand?.has_logo ? company : brand?.product}
        logo={brand?.has_logo ? `/branding/logo?v=${brand.logoVersion ?? 0}` : null}
      />

      <nav aria-label="Main">
        <a href="#/" aria-current={page === "assistant" ? "page" : undefined}>Assistant</a>
        <a href="#/documents" aria-current={page === "documents" ? "page" : undefined}>
          Documents
          {documentCount > 0 && <span className="nav-count">{documentCount}</span>}
        </a>
        <a href="#/dashboard" aria-current={page === "dashboard" ? "page" : undefined}>Dashboard</a>
        {isAdmin(user.role) && (
          <a href="#/team" aria-current={page === "team" ? "page" : undefined}>Team</a>
        )}
        {isAdmin(user.role) && (
          <a href="#/admin" aria-current={page === "admin" ? "page" : undefined}>Admin</a>
        )}
        {operator && (
          <a href="#/operator" aria-current={page === "operator" ? "page" : undefined}>Operator</a>
        )}
        <a href="#/settings" aria-current={page === "settings" ? "page" : undefined}>Settings</a>
      </nav>

      <button className="new-button" aria-label="New conversation" onClick={onNew} disabled={busy}>
        New<span> conversation</span>
      </button>

      {history.length > 0 && (
        <>
          <section className="history" aria-labelledby="history-heading">
            <h2 id="history-heading">Recent conversations</h2>
            {conversations}
          </section>

          {/* The same list as a menu, for narrow screens. */}
          <details className="history-menu">
            <summary>Recent</summary>
            {conversations}
          </details>
        </>
      )}

      <div className="account">
        <span title={user.email}>
          {user.name}
          {company && <span className="account-company">{company} · {ROLE_NAMES[user.role]}</span>}
        </span>
        <button onClick={onSignOut}>Sign out</button>
      </div>
    </header>
  );
}
