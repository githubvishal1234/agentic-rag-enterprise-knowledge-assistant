import { useState } from "react";
import { request } from "../api.js";

const save = (result, rating, comment) =>
  request("/feedback", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ answer_id: result.answer_id, rating, comment }),
  });

export default function Feedback({ result }) {
  const [rating, setRating] = useState(result.rating ?? null);
  const [asking, setAsking] = useState(false);
  const [comment, setComment] = useState("");
  const [message, setMessage] = useState("");

  async function send(next, text) {
    const previous = rating;
    setRating(next);
    setMessage("");
    try {
      await save(result, next, text);
      // The page keeps the answer when you switch pages; keep its rating too.
      result.rating = next;
      return true;
    } catch (error) {
      setRating(previous);
      setMessage(`Not saved. ${error.message}`);
      return false;
    }
  }

  async function rate(choice) {
    const next = rating === choice ? null : choice;
    const saved = await send(next);
    setAsking(saved && next === "down");
    if (saved && next === "up") setMessage("Thanks.");
  }

  async function submit(event) {
    event.preventDefault();
    if (await send("down", comment)) {
      setAsking(false);
      setMessage("Thanks, an admin can see this.");
    }
  }

  return (
    <div className="feedback">
      <span>Was this right?</span>
      <button aria-pressed={rating === "up"} onClick={() => rate("up")}>Yes</button>
      <button aria-pressed={rating === "down"} onClick={() => rate("down")}>No</button>
      <span role="status">{message}</span>

      {asking && (
        <form onSubmit={submit}>
          <label htmlFor={`why-${result.answer_id}`}>What was wrong? (optional)</label>
          <div>
            <input
              id={`why-${result.answer_id}`}
              type="text"
              maxLength={1000}
              value={comment}
              onChange={(event) => setComment(event.target.value)}
            />
            <button className="button" type="submit">Send</button>
          </div>
        </form>
      )}
    </div>
  );
}
