import { useState } from "react";
import { request } from "../api.js";
import Loading from "../components/Loading.jsx";
import { useLoaded } from "../useLoaded.js";

const LIMITS = [
  ["max_users", "People"],
  ["max_documents", "Documents"],
  ["max_questions_month", "Questions a month"],
];

const used = (value, limit, one, many) =>
  `${limit == null ? value : `${value} of ${limit}`} ${(limit ?? value) === 1 ? one : many}`;
const when = (seconds) =>
  seconds ? new Date(seconds * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "None yet";

// For whoever runs the service: every company, its usage this month, its plan.
export default function Operator({ me, onExpired }) {
  const { data, error, reload } = useLoaded("/operator/workspaces", onExpired);
  const [editing, setEditing] = useState(null);
  const [problem, setProblem] = useState(null);

  async function change(id, body, method = "PATCH") {
    setProblem(null);
    try {
      await request(`/operator/workspaces/${id}`, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setEditing(null);
      reload();
    } catch (failure) {
      if (failure.status === 401) onExpired();
      else setProblem(failure.message);
    }
  }

  return (
    <main className="page documents">
      <div className="documents-inner">
        <h1>Operator</h1>
        <p className="lead">
          Every company using the service, its use this month, and its plan. Only operators
          see this page.
        </p>
        {problem && <p className="error-text" role="alert">{problem}</p>}

        {!data ? (
          <Loading error={error} reload={reload} />
        ) : (
          <ul className="log">
            {data.map((company) => (
              <li key={company.id}>
                <p className="log-title">
                  {company.name}
                  {company.id === me.workspaceId && <span className="muted"> (yours)</span>}
                  {company.status === "suspended" && <strong className="error-text"> Suspended</strong>}
                </p>
                <p className="log-meta">
                  <span>{company.plan || "No plan"}</span>
                  <span>{used(company.users, company.max_users, "person", "people")}</span>
                  <span>{used(company.usage.documents, company.max_documents, "document", "documents")}</span>
                  <span>{used(company.usage.questions, company.max_questions_month, "question", "questions")} this month</span>
                  <span>{company.usage.tokens.toLocaleString("en-US")} tokens this month</span>
                  <span>Last question: {when(company.usage.last_question)}</span>
                </p>

                {editing === company.id ? (
                  <PlanForm company={company} onSave={(body) => change(company.id, body)} onCancel={() => setEditing(null)} />
                ) : (
                  <div className="team-actions">
                    <button className="text-button" onClick={() => setEditing(company.id)}>Change plan</button>
                    {company.id !== me.workspaceId && (
                      <button
                        className="text-button danger"
                        onClick={() => {
                          const typed = window.prompt(
                            `This deletes ${company.name}'s documents, conversations, people and logs for good. Type ${company.name} to confirm.`,
                          );
                          if (typed) {
                            change(company.id, { company: typed }, "DELETE");
                          }
                        }}
                      >
                        Delete
                      </button>
                    )}
                    {company.id !== me.workspaceId && (
                      company.status === "suspended" ? (
                        <button className="text-button" onClick={() => change(company.id, { status: "active" })}>
                          Reactivate
                        </button>
                      ) : (
                        <button
                          className="text-button danger"
                          onClick={() => window.confirm(`Suspend ${company.name}? Its people can't use the service until you reactivate it.`)
                            && change(company.id, { status: "suspended" })}
                        >
                          Suspend
                        </button>
                      )
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </main>
  );
}

function PlanForm({ company, onSave, onCancel }) {
  const [fields, setFields] = useState({
    plan: company.plan ?? "",
    ...Object.fromEntries(LIMITS.map(([key]) => [key, company[key] ?? ""])),
  });

  function submit(event) {
    event.preventDefault();
    const number = (value) => (value === "" ? null : Number(value));
    onSave({
      plan: fields.plan.trim() || null,
      ...Object.fromEntries(LIMITS.map(([key]) => [key, number(fields[key])])),
    });
  }

  return (
    <form className="plan-form" onSubmit={submit}>
      <label>
        <span>Plan name</span>
        <input value={fields.plan} maxLength={80} onChange={(event) => setFields({ ...fields, plan: event.target.value })} />
      </label>
      {LIMITS.map(([key, label]) => (
        <label key={key}>
          <span>{label}</span>
          <input
            type="number"
            min="1"
            placeholder="No limit"
            value={fields[key]}
            onChange={(event) => setFields({ ...fields, [key]: event.target.value })}
          />
        </label>
      ))}
      <div className="team-actions">
        <button className="button primary" type="submit">Save plan</button>
        <button className="button" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
