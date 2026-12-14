import { useEffect, useState } from "react";
import { request } from "./api.js";

// { data, error, reload } for a GET endpoint, loaded when the page opens.
export function useLoaded(path, onExpired) {
  const [state, setState] = useState({});
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    // A null path loads nothing (e.g. data only admins may read).
    if (!path) return undefined;
    let current = true;
    request(path)
      .then((data) => current && setState({ data }))
      .catch((error) => {
        if (!current) return;
        if (error.status === 401) onExpired();
        else setState({ error });
      });
    return () => {
      current = false;
    };
    // onExpired is a new function on every render of the parent.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, attempt]);

  return { ...state, reload: () => { setState({}); setAttempt((n) => n + 1); } };
}
