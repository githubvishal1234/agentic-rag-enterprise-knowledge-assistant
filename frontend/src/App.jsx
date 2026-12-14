import { useEffect, useState } from "react";
import { request } from "./api.js";
import SignIn from "./pages/SignIn.jsx";
import { saveThread, storeHistory } from "./storage.js";
import Workspace from "./Workspace.jsx";

const inviteToken = () => window.location.hash.match(/^#\/invite\/([\w-]+)$/)?.[1] ?? null;

// The company's colour for buttons and links (checked by the server to keep
// white text readable), or the default teal.
function applyAccent(accent) {
  const root = document.documentElement.style;
  if (accent) {
    root.setProperty("--action", accent);
    root.setProperty("--action-hover", `color-mix(in srgb, ${accent} 82%, black)`);
  } else {
    root.removeProperty("--action");
    root.removeProperty("--action-hover");
  }
}

export default function App() {
  // undefined while checking; then { user, workspace, signup_open, product } from /me.
  const [me, setMe] = useState(undefined);

  useEffect(() => {
    request("/me")
      .then(setMe)
      // Server unreachable: the sign-in page reports it when used.
      .catch(() => setMe({ user: null, workspace: null, signup_open: false, product: "Enterprise Knowledge Assistant" }));
  }, []);

  const accent = me?.user ? me.workspace?.accent : null;
  const title = me?.user && me.workspace ? `${me.workspace.name} · ${me.product}` : me?.product;
  useEffect(() => applyAccent(accent), [accent]);
  useEffect(() => {
    if (title) document.title = title;
  }, [title]);

  if (me === undefined) return null;

  if (!me.user) {
    return (
      <SignIn
        product={me.product}
        signupOpen={me.signup_open}
        inviteToken={inviteToken()}
        onSignedIn={setMe}
      />
    );
  }

  async function signOut() {
    await request("/logout", { method: "POST" }).catch(() => {});
    saveThread(null);
    storeHistory([]);
    setMe({ ...me, user: null, workspace: null });
  }

  return (
    <Workspace
      user={me.user}
      company={me.workspace?.name}
      brand={{ ...me.workspace, product: me.product }}
      onBrandChange={(change) =>
        setMe((current) => ({ ...current, workspace: { ...current.workspace, ...change } }))}
      onSignOut={signOut}
      onExpired={() => setMe((current) => ({ ...current, user: null }))}
    />
  );
}
