import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, apiError } from "../services/api.js";
import HoldPanel from "../components/HoldPanel.jsx";
import { Alert, AvailabilityBar, Badge, Button, Card, Page, Spinner } from "../components/ui.jsx";
import { fmtDate } from "../utils/format.js";

const MAX_PER_HOLD = 10;

export default function EventDetail() {
  const { id } = useParams();
  const [ev, setEv] = useState(null);
  const [hold, setHold] = useState(null);
  const [seats, setSeats] = useState(1);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  const refresh = useCallback(async () => {
    try { setEv(await api.event(id)); } catch (e) { setErr(apiError(e).message); }
  }, [id]);

  // initial load + resume an existing ACTIVE hold for this event (e.g. after page refresh)
  useEffect(() => {
    refresh();
    api.myBookings().then((m) => {
      const h = m.holds.find((x) => x.event_id === id && x.status === "ACTIVE" && x.remaining_seconds > 0);
      if (h) setHold(h);
    }).catch(() => {});
  }, [id, refresh]);

  // live availability
  useEffect(() => {
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, [refresh]);

  async function placeHold() {
    setBusy(true); setErr(""); setOk("");
    try {
      setHold(await api.createHold(id, seats));
      refresh();
    } catch (e) {
      const er = apiError(e);
      setErr(er.code === "INSUFFICIENT_SEATS" ? "Not enough seats left for that quantity." : er.message);
      refresh();
    } finally { setBusy(false); }
  }

  function onDone(r) {
    setHold(null);
    setOk(r.type === "confirmed" ? "Booking confirmed! See it under My bookings." : "Hold cancelled and seats released.");
    refresh();
  }
  function onExpired() {
    setErr("Your hold expired and the seats were released.");
    setHold(null);
    refresh();
  }

  if (!ev) return <Page title="Event"><Alert>{err}</Alert>{!err && <Spinner />}</Page>;

  const maxSeats = Math.max(1, Math.min(MAX_PER_HOLD, ev.available_seats));
  const past = new Date(ev.event_date) < new Date();

  return (
    <Page title={ev.event_name} subtitle={`${ev.venue} · ${fmtDate(ev.event_date)}`}
      actions={<Link to="/events" className="text-sm text-indigo-600 underline">← All events</Link>}>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <p className="mb-4 whitespace-pre-line text-slate-700">{ev.description || "No description provided."}</p>
          <AvailabilityBar available={ev.available_seats} capacity={ev.capacity} />
          <dl className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
            <div><dt className="text-slate-500">Capacity</dt><dd className="text-lg font-bold">{ev.capacity}</dd></div>
            <div><dt className="text-slate-500">Available</dt><dd className="text-lg font-bold">{ev.available_seats}</dd></div>
            <div><dt className="text-slate-500">Held now</dt><dd className="text-lg font-bold">{ev.active_held_seats}</dd></div>
            <div><dt className="text-slate-500">Booked</dt><dd className="text-lg font-bold">{ev.confirmed_booked_seats}</dd></div>
          </dl>
          <p className="mt-3 text-xs text-slate-500">Availability refreshes every few seconds.</p>
        </Card>

        <Card>
          <Alert>{err}</Alert>
          <Alert kind="success">{ok}</Alert>
          {hold ? (
            <HoldPanel hold={hold} onDone={onDone} onExpired={onExpired} />
          ) : past ? (
            <p className="text-sm text-slate-600">This event has already taken place.</p>
          ) : ev.available_seats === 0 ? (
            <div><Badge status="EXPIRED" /><p className="mt-2 text-sm text-slate-600">Sold out right now. Held seats are released if not confirmed — check back soon.</p></div>
          ) : (
            <div className="space-y-3">
              <label className="block text-sm font-medium">Seats
                <select value={seats} onChange={(e) => setSeats(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2">
                  {Array.from({ length: maxSeats }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
              <Button onClick={placeHold} disabled={busy} className="w-full">{busy ? "Holding…" : "Hold seats"}</Button>
              <p className="text-xs text-slate-500">Seats are reserved for a short time while you confirm.</p>
            </div>
          )}
        </Card>
      </div>
    </Page>
  );
}
