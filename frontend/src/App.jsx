import { useEffect, useState } from "react";
import { request } from "./api.js";
import SignIn from "./pages/SignIn.jsx";
import { saveThread, storeHistory } from "./storage.js";
import Workspace from "./Workspace.jsx";

export default function App() {
  // undefined while checking; then { role, auth_required } from /me.
  const [me, setMe] = useState(undefined);

  useEffect(() => {
    request("/me")
      .then(setMe)
      // Server unreachable: show the workspace, which explains the problem.
      .catch(() => setMe({ role: "admin", auth_required: false }));
  }, []);

  if (me === undefined) return null;

  if (!me.role) {
    return <SignIn onSignedIn={(role) => setMe({ ...me, role })} />;
  }

  async function signOut() {
    await request("/logout", { method: "POST" }).catch(() => {});
    saveThread(null);
    storeHistory([]);
    setMe({ ...me, role: null });
  }

  return (
    <Workspace
      role={me.role}
      onSignOut={me.auth_required ? signOut : null}
      onExpired={() => setMe((current) => ({ ...current, role: null }))}
    />
  );
}
