// What a page shows until its data is there.
export default function Loading({ error, reload }) {
  if (!error) return <p className="muted" role="status">Loading…</p>;
  return (
    <div className="turn-error" role="alert">
      <p>Couldn't load this page. {error.message}</p>
      <button className="button" onClick={reload}>Try again</button>
    </div>
  );
}
