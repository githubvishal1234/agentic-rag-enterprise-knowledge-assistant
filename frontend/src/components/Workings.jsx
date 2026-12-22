const asNumber = new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 });
const show = (value) => (typeof value === "number" ? asNumber.format(value) : value ?? "");

// What was actually computed behind the figures, so they can be checked.
export default function Workings({ workings }) {
  return (
    <details className="workings">
      <summary>How this was calculated</summary>
      {workings.map((working, index) => (
        <section key={index}>
          {working.kind === "calculation" && (
            <p className="sum">{working.expression} = <strong>{working.result}</strong></p>
          )}
          {working.sources?.map((source) => <p key={source}><strong>{source}</strong></p>)}
          {working.kind === "query" && <Query working={working} />}
          {working.kind === "statement" && <Statement working={working} />}
          {working.notes?.map((note) => <p key={note} className="muted">{note}</p>)}
        </section>
      ))}
    </details>
  );
}

function Query({ working }) {
  return (
    <>
      <pre>{working.sql}</pre>
      <div className="table-scroll" tabIndex={0}>
        <table>
          <thead>
            <tr>{working.columns.map((name, i) => <th key={i} scope="col">{name}</th>)}</tr>
          </thead>
          <tbody>
            {working.rows.map((row, i) => (
              <tr key={i}>
                {row.map((value, j) => (
                  <td key={j} className={typeof value === "number" ? "number" : undefined}>{show(value)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {working.rows.length === 0 && <p className="muted">No rows matched.</p>}
      {working.matched > working.rows.length ? (
        <p className="muted">
          These are {working.rows.length} of the {asNumber.format(working.matched)} rows that match. The
          rest weren't looked up.
        </p>
      ) : working.truncated && (
        <p className="muted">Only the first {working.rows.length} rows are shown.</p>
      )}
    </>
  );
}

function Statement({ working }) {
  return (
    <>
      <h3>{working.title}</h3>
      {working.warnings.map((warning) => <p key={warning} className="error-text">{warning}</p>)}
      {working.sections.map((section) => (
        <div key={section.heading} className="table-scroll" tabIndex={0}>
          <table>
            <thead>
              <tr><th scope="col" colSpan={3}>{section.heading}</th></tr>
            </thead>
            <tbody>
              {section.lines.map(([name, ...amounts]) => (
                <tr key={name}>
                  <td>{name}</td>
                  {amounts.map((amount, i) => <td key={i} className="number">{amount}</td>)}
                </tr>
              ))}
              <tr className="total">
                <td>{section.total_label}</td>
                <td className="number" colSpan={2}>{section.total}</td>
              </tr>
            </tbody>
          </table>
        </div>
      ))}
    </>
  );
}
