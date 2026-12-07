import { useState } from "react";
import { api, apiError } from "../services/api.js";
import { fmtClock, useCountdown } from "../hooks/useCountdown.js";
import { idempotencyKeyFor } from "../utils/format.js";
import { Alert, Button } from "./ui.jsx";

/** Shows a live hold with a visual countdown + confirm/cancel. Server stays the authority. */
export default function HoldPanel({ hold, onDone, onExpired }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const left = useCountdown(hold.remaining_seconds, hold.hold_id, () => onExpired?.(hold));
  const lapsed = left === 0;

  async function confirm() {
    setBusy(true); setErr("");
    try {
      // Same key for the same hold, even across double-clicks, retries and page refreshes.
      const booking = await api.confirmHold(hold.hold_id, idempotencyKeyFor(hold.hold_id));
      onDone?.({ type: "confirmed", booking });
    } catch (e) {
      const er = apiError(e);
      setErr(er.code === "HOLD_EXPIRED" ? "Your hold expired and the seats were released." : er.message);
      if (er.code === "HOLD_EXPIRED") onExpired?.(hold);
    } finally { setBusy(false); }
  }

  async function cancel() {
    setBusy(true); setErr("");
    try {
      await api.cancelHold(hold.hold_id);
      onDone?.({ type: "cancelled" });
    } catch (e) { setErr(apiError(e).message); }
    finally { setBusy(false); }
  }

  return (
    <div className={`rounded-xl border p-4 ${lapsed ? "border-slate-300 bg-slate-100" : "border-amber-300 bg-amber-50"}`}>
      <Alert>{err}</Alert>
      <p className="font-semibold">
        {lapsed ? "This hold has expired." : `Your ${hold.seat_count} seat${hold.seat_count > 1 ? "s are" : " is"} temporarily reserved.`}
      </p>
      <p className="my-2 text-sm text-slate-700">
        Time remaining: <span className="font-mono text-2xl font-bold tabular-nums" data-testid="countdown">{fmtClock(left)}</span>
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="success" onClick={confirm} disabled={busy || lapsed}>Confirm Booking</Button>
        <Button variant="danger" onClick={cancel} disabled={busy || lapsed}>Cancel Hold</Button>
      </div>
      <p className="mt-2 text-xs text-slate-500">The timer is a display only; the server decides when a hold expires.</p>
    </div>
  );
}
