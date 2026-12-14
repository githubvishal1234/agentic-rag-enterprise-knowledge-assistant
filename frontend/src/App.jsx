import { useEffect, useState } from "react";
import { request } from "./api.js";
import SignIn from "./pages/SignIn.jsx";
import { saveThread, storeHistory } from "./storage.js";
import Workspace from "./Workspace.jsx";

const inviteToken = () => window.location.hash.match(/^#\/invite\/([\w-]+)$/)?.[1] ?? null;

export default function App() {
  // undefined while checking; then { user, workspace, signup_open } from /me.
  const [me, setMe] = useState(undefined);

  useEffect(() => {
    request("/me")
      .then(setMe)
      // Server unreachable: the sign-in page reports it when used.
      .catch(() => setMe({ user: null, workspace: null, signup_open: false }));
  }, []);

  if (me === undefined) return null;

  if (!me.user) {
    return <SignIn signupOpen={me.signup_open} inviteToken={inviteToken()} onSignedIn={setMe} />;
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
      onSignOut={signOut}
      onExpired={() => setMe((current) => ({ ...current, user: null }))}
    />
  );
}
