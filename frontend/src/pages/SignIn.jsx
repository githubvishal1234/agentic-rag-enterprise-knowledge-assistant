import { useState } from "react";
import { request } from "../api.js";
import { Brand } from "../components/Sidebar.jsx";

export default function SignIn({ onSignedIn }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);

    try {
      const { role } = await request("/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      onSignedIn(role);
    } catch (failure) {
      setError(failure.message);
      setBusy(false);
    }
  }

  return (
    <div className="signin">
      <div className="signin-brand">
        <Brand />
        <p>
          Ask your company's documents. <mark>Check every answer against the
          passage it came from.</mark>
        </p>
      </div>

      <main>
        <form onSubmit={submit}>
          <h1>Sign in</h1>
          <p className="muted">Use the password your administrator gave you.</p>

          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={password}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? "signin-error" : undefined}
            onChange={(event) => setPassword(event.target.value)}
          />

          {error && <p id="signin-error" className="error-text" role="alert">{error}</p>}

          <button className="button primary" type="submit" disabled={busy || !password}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </main>
    </div>
  );
}
