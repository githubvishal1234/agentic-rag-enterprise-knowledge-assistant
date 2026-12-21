import { useEffect, useState } from "react";
import { request } from "../api.js";
import { Brand } from "../components/Sidebar.jsx";

// Sign in, create a company account, or accept an invitation (#/invite/<token>).
export default function SignIn({ product, emailEnabled, signupOpen, inviteToken, resetToken, onSignedIn }) {
  const [mode, setMode] = useState(inviteToken ? "invite" : resetToken ? "reset" : "signin");
  // For an invitation: { workspace, role }, or an error.
  const [invite, setInvite] = useState(null);
  const [fields, setFields] = useState({ company: "", name: "", email: "", password: "" });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!inviteToken && !resetToken) return;
    const path = inviteToken ? `/invites/${encodeURIComponent(inviteToken)}` : `/reset/${encodeURIComponent(resetToken)}`;
    request(path)
      .then(setInvite)
      .catch((failure) => setInvite({ error: failure.message }));
  }, [inviteToken, resetToken]);

  const set = (name) => (event) => setFields({ ...fields, [name]: event.target.value });

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);

    const { company, name, email, password } = fields;
    const [path, body] = {
      signin: ["/login", { email, password }],
      signup: ["/signup", { company, name, email, password }],
      invite: [`/invites/${encodeURIComponent(inviteToken)}/accept`, { name, email, password }],
      reset: [`/reset/${encodeURIComponent(resetToken)}`, { password }],
      forgot: ["/forgot", { email }],
    }[mode];

    try {
      const me = await request(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (mode === "forgot") {
        setInvite({ sent: me.message });
        setBusy(false);
        return;
      }
      if (mode === "invite" || mode === "reset") window.location.hash = "#/";
      onSignedIn(me);
    } catch (failure) {
      setError(failure.message);
      setBusy(false);
    }
  }

  const field = (name, label, type = "text", autoComplete = undefined) => (
    <>
      <label htmlFor={name}>{label}</label>
      <input
        id={name}
        type={type}
        autoComplete={autoComplete}
        required
        value={fields[name]}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? "signin-error" : undefined}
        onChange={set(name)}
      />
    </>
  );

  const heading = {
    signin: "Sign in",
    signup: "Create your company's account",
    invite: invite?.workspace ? `Join ${invite.workspace}` : "Join your team",
    reset: invite?.name ? `New password for ${invite.name}` : "Set a new password",
    forgot: "Forgot your password?",
  }[mode];

  return (
    <div className="signin">
      <div className="signin-brand">
        <Brand name={product} />
        <p>
          Ask your company's documents. <mark>Check every answer against the
          passage it came from.</mark>
        </p>
      </div>

      <main>
        <form onSubmit={submit}>
          <h1>{heading}</h1>

          {mode === "forgot" && invite?.sent ? (
            <p role="status">{invite.sent}</p>
          ) : (mode === "invite" || mode === "reset") && invite?.error ? (
            <p className="error-text" role="alert">{invite.error}</p>
          ) : (
            <>
              {mode === "signup" && (
                <p className="muted">You'll be the owner and can invite your colleagues.</p>
              )}
              {mode === "invite" && invite && (
                <p className="muted">
                  You've been invited as {invite.role === "admin" ? "an admin" : "a member"}.
                </p>
              )}

              {mode === "signup" && field("company", "Company name", "text", "organization")}
              {(mode === "signup" || mode === "invite") && field("name", "Your name", "text", "name")}
              {mode === "forgot" && (
                <p className="muted">We'll email you a link to set a new password.</p>
              )}
              {mode !== "reset" && field("email", "Work email", "email", "email")}
              {mode !== "forgot" && field("password", mode === "reset" ? "New password" : "Password", "password",
                mode === "signin" ? "current-password" : "new-password")}
              {mode !== "signin" && mode !== "forgot" && <p className="muted hint">At least 10 characters.</p>}

              {error && <p id="signin-error" className="error-text" role="alert">{error}</p>}

              <button className="button primary" type="submit" disabled={busy}>
                {busy ? "One moment…" : { signin: "Sign in", signup: "Create account", invite: "Join", reset: "Set password", forgot: "Email me a link" }[mode]}
              </button>
            </>
          )}

          {mode === "signin" && emailEnabled && (
            <p className="muted switch">
              <button type="button" className="text-button" onClick={() => { setMode("forgot"); setError(null); }}>
                Forgot your password?
              </button>
            </p>
          )}
          {mode === "forgot" && (
            <p className="muted switch">
              <button type="button" className="text-button" onClick={() => { setMode("signin"); setInvite(null); setError(null); }}>
                Back to sign in
              </button>
            </p>
          )}
          {mode === "signin" && signupOpen && (
            <p className="muted switch">
              New here?{" "}
              <button type="button" className="text-button" onClick={() => { setMode("signup"); setError(null); }}>
                Create a company account
              </button>
            </p>
          )}
          {mode === "signup" && (
            <p className="muted switch">
              Already have an account?{" "}
              <button type="button" className="text-button" onClick={() => { setMode("signin"); setError(null); }}>
                Sign in
              </button>
            </p>
          )}
        </form>
      </main>
    </div>
  );
}
