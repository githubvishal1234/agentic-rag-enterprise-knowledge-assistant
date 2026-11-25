import { useState } from "react";
import Loading from "../components/Loading.jsx";
import { useLoaded } from "../useLoaded.js";

const count = new Intl.NumberFormat("en-US");
const number = (value) => (value == null ? "None yet" : count.format(value));
const day = (iso, options = { day: "numeric", month: "short" }) =>
  new Date(`${iso}T12:00`).toLocaleDateString("en-GB", options);

const OUTCOMES = [
  ["answered", "Answered"],
  ["not_found", "Not in the documents"],
  ["gave_up", "Couldn't finish"],
  ["error", "Failed"],
  ["stopped", "Left before the answer"],
];
const TOOLS = {
  search_documents: "Searched the documents",
  read_document: "Read a section",
  list_documents: "Listed the documents",
  calculate: "Calculated",
  list_tables: "Listed the tables",
  query_table: "Queried a table",
  financial_statement: "Prepared a statement",
};

export default function Dashboard({ onExpired }) {
  const [days, setDays] = useState(14);
  const { data, error, reload } = useLoaded(`/stats?days=${days}`, onExpired);

  return (
    <main className="page documents">
      <div className="documents-inner">
        <div className="page-head">
          <h1>Dashboard</h1>
          <label>
            <span className="visually-hidden">Period</span>
            <select value={days} onChange={(event) => setDays(Number(event.target.value))}>
              <option value={7}>Last 7 days</option>
              <option value={14}>Last 14 days</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
            </select>
          </label>
        </div>

        {data ? <Figures data={data} /> : <Loading error={error} reload={reload} />}
      </div>
    </main>
  );
}

function Figures({ data }) {
  return (
    <>
      <p className="lead">
        {number(data.documents)} {data.documents === 1 ? "document" : "documents"} with{" "}
        {number(data.passages)} searchable passages
        {data.tables > 0 && (
          <>, and {number(data.tables)} {data.tables === 1 ? "table" : "tables"} with{" "}
            {number(data.table_rows)} rows to calculate from</>
        )}
        . {data.llm_configured ? "Answers are on." : "Answers are off until an AI model is configured."}
      </p>

      {data.questions === 0 ? (
        <p className="empty">
          No questions in this period. Figures appear here as people <a href="#/">ask</a>.
        </p>
      ) : (
        <>
          <dl className="figures">
            <Figure label="Questions" value={number(data.questions)} />
            <Figure
              label="Typical answer time"
              value={data.median_seconds == null ? "None yet" : `${data.median_seconds} s`}
              detail={data.p95_seconds != null && `Slowest 1 in 20: ${data.p95_seconds} s or more`}
            />
            <Figure
              label="Tokens per question"
              value={number(data.tokens_per_question)}
              detail={data.total_tokens != null && `${number(data.total_tokens)} in total`}
            />
            <Figure
              label="Rated right"
              value={data.feedback.up + data.feedback.down === 0
                ? "None yet"
                : `${data.feedback.up} of ${data.feedback.up + data.feedback.down}`}
            />
          </dl>

          <Daily rows={data.per_day} />

          <div className="breakdowns">
            <Breakdown
              title="How questions ended"
              rows={OUTCOMES.map(([key, label]) => [label, data.statuses[key]]).filter(([, n]) => n > 0)}
            />
            <Breakdown
              title="What the assistant did"
              rows={Object.entries(data.tools).map(([key, n]) => [TOOLS[key] ?? key, n])}
            />
          </div>
        </>
      )}
    </>
  );
}

function Figure({ label, value, detail }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
      {detail && <dd className="detail">{detail}</dd>}
    </div>
  );
}

function Daily({ rows }) {
  const [active, setActive] = useState(null);
  const top = Math.max(...rows.map((row) => row.questions));
  const total = (n) => `${n} ${n === 1 ? "question" : "questions"}`;

  return (
    <section aria-labelledby="daily-heading">
      <div className="chart-head">
        <h2 id="daily-heading">Questions per day</h2>
        <p className="muted" aria-live="polite">
          {active
            ? `${day(active.date, { weekday: "long", day: "numeric", month: "short" })}: ${total(active.questions)}`
            : `Busiest day: ${total(top)}`}
        </p>
      </div>
      <div className="daily" aria-hidden="true" onMouseLeave={() => setActive(null)}>
        {rows.map((row) => (
          <div key={row.date} className="daily-slot" onMouseEnter={() => setActive(row)}>
            <div style={{ height: `${(row.questions / top) * 100}%` }} />
          </div>
        ))}
      </div>
      <div className="daily-axis" aria-hidden="true">
        <span>{day(rows[0].date)}</span>
        <span>{day(rows.at(-1).date)}</span>
      </div>
      <details className="workings">
        <summary>Show as a table</summary>
        <table>
          <thead><tr><th scope="col">Day</th><th scope="col" className="number">Questions</th></tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.date}><td>{day(row.date)}</td><td className="number">{row.questions}</td></tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  );
}

function Breakdown({ title, rows }) {
  const top = Math.max(...rows.map(([, n]) => n));
  return (
    <section>
      <h2>{title}</h2>
      {rows.length === 0 && <p className="muted">Nothing yet.</p>}
      <ul className="bars">
        {rows.map(([label, n]) => (
          <li key={label}>
            <span>{label}</span>
            <span className="bar"><span style={{ width: `${(n / top) * 100}%` }} /></span>
            <span className="number">{count.format(n)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
