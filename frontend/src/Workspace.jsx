import { useCallback, useEffect, useState } from "react";
import { request, streamChat, uploadFiles } from "./api.js";
import Sidebar from "./components/Sidebar.jsx";
import SourcePreview from "./components/SourcePreview.jsx";
import Admin from "./pages/Admin.jsx";
import Assistant from "./pages/Assistant.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Documents from "./pages/Documents.jsx";
import Settings from "./pages/Settings.jsx";
import Team from "./pages/Team.jsx";
import Operator from "./pages/Operator.jsx";
import { loadHistory, savedThread, saveThread, storeHistory } from "./storage.js";
import { inRequests, problemWith } from "./uploads.js";
import { isAdmin } from "./roles.js";

// Hash routes: the API already owns paths like /documents.
const PAGES = ["documents", "dashboard", "team", "admin", "operator", "settings"];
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
export default function Workspace({
  user, company, brand, operator, emailEnabled, onBrandChange, onSignOut, onExpired,
}) {
  const admin = isAdmin(user.role);
  const requested = usePage();
  const allowed = (name) => (name === "operator" ? operator : !["admin", "team"].includes(name) || admin);
  const page = allowed(requested) ? requested : "assistant";
  // undefined while loading, null when the server can't be reached.
  const [health, setHealth] = useState(undefined);
  // undefined while loading, null when the list couldn't be loaded.
  const [documents, setDocuments] = useState(undefined);
  const [turns, setTurns] = useState([]);
  const [threadId, setThreadId] = useState(savedThread);
  const [history, setHistory] = useState(loadHistory);
  // Groups of files sent together: { id, jobId?, progress?, files: [...] },
  // each file { name, status, error?, chunks?, tables?, detail?, inside? }.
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

    // Uploads still being read after a page reload.
    if (admin) {
      request("/ingest/jobs")
        .then((jobs) => jobs.filter((job) => !job.done).forEach((job) => {
          const id = crypto.randomUUID();
          setUploads((all) => [...all, { id, jobId: job.id, files: job.files, originals: {} }]);
          follow(id, job.id);
        }))
        .catch(() => {});
    }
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

  const changeGroup = (id, change) =>
    setUploads((all) => all.map((group) => (group.id === id ? { ...group, ...change(group) } : group)));

  // Files go up in requests of up to 100; the server queues them and reads
  // them in the background, and each request's job is followed until done.
  async function upload(files, groupIds = []) {
    const names = new Set(files.map((file) => file.name));
    const refused = files.filter(problemWith);
    const groups = inRequests(files.filter((file) => !problemWith(file))).map((part) => ({
      id: crypto.randomUUID(),
      progress: 0,
      originals: Object.fromEntries(part.map((file) => [file.name, file])),
      files: part.map((file) => ({ name: file.name, status: "sending" })),
    }));
    if (refused.length) {
      groups.unshift({
        id: crypto.randomUUID(),
        originals: {},
        files: refused.map((file) => ({ name: file.name, status: "failed", error: problemWith(file) })),
      });
    }

    // A retried file replaces its earlier failure.
    setUploads((all) => [
      ...groups,
      ...all
        .map((group) => ({
          ...group,
          files: group.files.filter((file) => !(names.has(file.name) && file.status === "failed")),
        }))
        .filter((group) => group.files.length),
    ]);

    for (const group of groups.filter((g) => g.progress !== undefined)) {
      try {
        const job = await uploadFiles(
          Object.values(group.originals),
          (progress) => changeGroup(group.id, () => ({ progress })),
          groupIds,
        );
        changeGroup(group.id, () => ({ jobId: job.id, files: job.files, progress: undefined }));
        follow(group.id, job.id);
      } catch (error) {
        if (error.status === 401) return onExpired();
        changeGroup(group.id, (current) => ({
          progress: undefined,
          files: current.files.map((file) => ({ ...file, status: "failed", error: error.message })),
        }));
      }
    }
  }

  // Polls a job until every file is finished, reloading the document list
  // whenever more of them have been added.
  async function follow(groupId, jobId) {
    let added = 0;
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      let job;
      try {
        job = await request(`/ingest/jobs/${jobId}`);
      } catch (error) {
        if (error.status === 401) return onExpired();
        if (error.status === 404) return; // the server restarted
        continue;
      }
      changeGroup(groupId, () => ({ files: job.files }));
      if (job.counts.added > added) {
        added = job.counts.added;
        loadDocuments();
      }
      if (job.done) return;
    }
  }

  // Throws when the server refuses, so the dialog can say why.
  async function remove(source) {
    await request(`/documents/${encodeURIComponent(source)}`, { method: "DELETE" });
    setUploads((all) => all
      .map((group) => ({ ...group, files: group.files.filter((file) => file.name !== source) }))
      .filter((group) => group.files.length));
    if (preview?.source === source) setPreview(null);
    await loadDocuments();
  }

  return (
    <div className={`app${preview ? " has-preview" : ""}`}>
      <Sidebar
        page={page}
        user={user}
        company={company}
        brand={brand}
        operator={operator}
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
          canEdit={admin}
          onUpload={upload}
          onClearFinished={() => setUploads((all) => all.filter((group) =>
            group.files.some((file) => ["sending", "waiting", "reading"].includes(file.status))))}
          onRemove={remove}
          onReload={loadDocuments}
          onPreview={(source) => setPreview({ source })}
        />
      ) : page === "dashboard" ? (
        <Dashboard onExpired={onExpired} />
      ) : page === "admin" ? (
        <Admin onExpired={onExpired} />
      ) : page === "operator" ? (
        <Operator me={{ workspaceId: brand?.id }} onExpired={onExpired} />
      ) : page === "team" ? (
        <Team me={user} emailEnabled={emailEnabled} onExpired={onExpired} />
      ) : page === "settings" ? (
        <Settings
          owner={user.role === "owner"}
          company={company}
          onDeleted={onSignOut}
          brand={admin ? brand : null}
          onBrandChange={onBrandChange}
          onExpired={onExpired}
          hasHistory={history.length > 0}
          onClearHistory={() => updateHistory(() => [])}
        />
      ) : (
        <Assistant
          canAdd={admin}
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
