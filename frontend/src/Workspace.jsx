import { useCallback, useEffect, useState } from "react";
import { request, streamChat, uploadFile } from "./api.js";
import Sidebar from "./components/Sidebar.jsx";
import SourcePreview from "./components/SourcePreview.jsx";
import Admin from "./pages/Admin.jsx";
import Assistant from "./pages/Assistant.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Documents from "./pages/Documents.jsx";
import Settings from "./pages/Settings.jsx";
import { loadHistory, savedThread, saveThread, storeHistory } from "./storage.js";

// Hash routes: the API already owns paths like /documents.
const PAGES = ["documents", "dashboard", "admin", "settings"];
const pageFromHash = () => PAGES.find((name) => window.location.hash === `#/${name}`) ?? "assistant";

function usePage() {
  const [page, setPage] = useState(pageFromHash);

  useEffect(() => {
    const update = () => setPage(pageFromHash());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);

  return page;
}

// State that outlives a page switch lives here: an answer keeps streaming and
// uploads keep going while the other page is open.
export default function Workspace({ role, onSignOut, onExpired }) {
  const requested = usePage();
  const page = requested === "admin" && role !== "admin" ? "assistant" : requested;
  // undefined while loading, null when the server can't be reached.
  const [health, setHealth] = useState(undefined);
  // undefined while loading, null when the list couldn't be loaded.
  const [documents, setDocuments] = useState(undefined);
  const [turns, setTurns] = useState([]);
  const [threadId, setThreadId] = useState(savedThread);
  const [history, setHistory] = useState(loadHistory);
  const [uploads, setUploads] = useState([]);
  // The document open beside the page: { source, chunkId? }.
  const [preview, setPreview] = useState(null);

  const cite = useCallback(
    (citation) => setPreview({ source: citation.source, chunkId: citation.chunk_id }),
    [],
  );

  const busy = turns.some((turn) => turn.status === "pending");

  function updateHistory(change) {
    setHistory((current) => {
      const next = change(current);
      storeHistory(next);
      return next;
    });
  }

  const loadDocuments = () =>
    request("/documents")
      .then(setDocuments)
      .catch((error) => {
        if (error.status === 401) onExpired();
        else setDocuments((current) => current ?? null);
      });

  useEffect(() => {
    request("/health").then(setHealth).catch(() => setHealth(null));
    loadDocuments();

    const saved = savedThread();
    if (saved) openConversation(saved);
    // Once, when the workspace opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function openConversation(id) {
    try {
      const conversation = await request(`/chat/${encodeURIComponent(id)}`);
      setTurns(
        conversation.turns.map((result) => ({
          id: crypto.randomUUID(),
          question: result.question,
          status: "done",
          result,
        })),
      );
      setThreadId(id);
      saveThread(id);
    } catch (error) {
      if (error.status === 401) return onExpired();
      // The server no longer has it (e.g. its data was cleared).
      if (error.status === 404) {
        updateHistory((current) => current.filter((item) => item.id !== id));
        if (id === threadId) startOver();
      }
    }
  }

  async function ask(question) {
    const id = crypto.randomUUID();
    setTurns((all) => [...all, { id, question, status: "pending" }]);

    const changeTurn = (change) =>
      setTurns((all) => all.map((turn) => (turn.id === id ? change(turn) : turn)));

    try {
      let result = null;

      await streamChat({ message: question, thread_id: threadId }, (event) => {
        if (event.type === "tool") {
          changeTurn((turn) => ({ ...turn, tools: [...(turn.tools ?? []), event] }));
        } else if (event.type === "text") {
          changeTurn((turn) => ({ ...turn, streamText: (turn.streamText ?? "") + event.delta }));
        } else if (event.type === "done") {
          result = event;
        } else if (event.type === "error") {
          throw new Error(event.detail);
        }
      });

      if (!result) throw new Error("The answer stopped before it finished.");

      setThreadId(result.thread_id);
      saveThread(result.thread_id);
      updateHistory((current) => {
        const existing = current.find((item) => item.id === result.thread_id);
        const entry = existing ?? { id: result.thread_id, title: question };
        // Most recently used first; keep the list short.
        return [entry, ...current.filter((item) => item !== existing)].slice(0, 20);
      });
      changeTurn((turn) => ({ ...turn, status: "done", result }));
    } catch (error) {
      if (error.status === 401) onExpired();
      changeTurn((turn) => ({ ...turn, status: "error", error: error.message }));
    }
  }

  function retry(turn) {
    setTurns((all) => all.filter((other) => other.id !== turn.id));
    ask(turn.question);
  }

  function startOver() {
    setTurns([]);
    setThreadId(null);
    saveThread(null);
    setPreview(null);
  }

  // One at a time: the server indexes files sequentially anyway.
  async function upload(files) {
    const queue = files.map((file) => ({ id: crypto.randomUUID(), file, status: "waiting" }));
    const retried = new Set(files.map((file) => file.name));
    setUploads((all) => [...queue, ...all.filter((item) => !retried.has(item.file.name))]);

    for (const { id, file } of queue) {
      const set = (changes) =>
        setUploads((all) => all.map((item) => (item.id === id ? { ...item, ...changes } : item)));

      set({ status: "sending", progress: 0 });
      try {
        const { chunks, tables } = await uploadFile(file, (progress) =>
          set(progress < 1 ? { progress } : { status: "indexing" }),
        );
        set({ status: "added", chunks, tables });
        await loadDocuments();
      } catch (error) {
        if (error.status === 401) return onExpired();
        set(error.status === 409
          ? { status: "duplicate" }
          : { status: "failed", error: error.message });
      }
    }
  }

  // Throws when the server refuses, so the dialog can say why.
  async function remove(source) {
    await request(`/documents/${encodeURIComponent(source)}`, { method: "DELETE" });
    setUploads((all) => all.filter((item) => item.file.name !== source));
    if (preview?.source === source) setPreview(null);
    await loadDocuments();
  }

  return (
    <div className={`app${preview ? " has-preview" : ""}`}>
      <Sidebar
        page={page}
        role={role}
        documentCount={documents?.length}
        history={history}
        currentThread={threadId}
        busy={busy}
        onOpen={(id) => {
          setPreview(null);
          openConversation(id);
          window.location.hash = "#/";
        }}
        onNew={() => {
          startOver();
          window.location.hash = "#/";
        }}
        onSignOut={onSignOut}
      />

      {page === "documents" ? (
        <Documents
          documents={documents}
          uploads={uploads}
          canEdit={role === "admin"}
          onUpload={upload}
          onDismiss={(id) => setUploads((all) => all.filter((item) => item.id !== id))}
          onRemove={remove}
          onReload={loadDocuments}
          onPreview={(source) => setPreview({ source })}
        />
      ) : page === "dashboard" ? (
        <Dashboard onExpired={onExpired} />
      ) : page === "admin" ? (
        <Admin onExpired={onExpired} />
      ) : page === "settings" ? (
        <Settings
          onExpired={onExpired}
          hasHistory={history.length > 0}
          onClearHistory={() => updateHistory(() => [])}
        />
      ) : (
        <Assistant
          health={health}
          documents={documents}
          turns={turns}
          busy={busy}
          onAsk={ask}
          onRetry={retry}
          onCite={cite}
        />
      )}

      {preview && (
        <SourcePreview
          key={preview.source}
          source={preview.source}
          chunkId={preview.chunkId}
          onClose={() => setPreview(null)}
          onExpired={onExpired}
        />
      )}
    </div>
  );
}
