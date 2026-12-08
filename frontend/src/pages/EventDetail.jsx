import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, apiError } from "../services/api.js";
import HoldPanel from "../components/HoldPanel.jsx";
import { Alert, AvailabilityBar, Badge, Button, Card, Page, Spinner } from "../components/ui.jsx";
import { fmtDate } from "../utils/format.js";

const DEFAULT_MAX_PER_HOLD = 10;

export default function EventDetail() {
  const { id } = useParams();
  const [ev, setEv] = useState(null);
  const [hold, setHold] = useState(null);
  const [maxPerHold, setMaxPerHold] = useState(DEFAULT_MAX_PER_HOLD);
  const [seats, setSeats] = useState(1);
  const [busy, setBusy] = useState(false);
  const [loadErr, setLoadErr] = useState("");
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  const refresh = useCallback(async () => {
    try {
      const data = await api.event(id);
      setEv(data);
      setLoadErr("");
      if (data.status === "CANCELLED") {
        setHold((prev) => {
          if (prev) setErr("This event was cancelled and active holds were released.");
          return null;
        });
      }
    } catch (e) {
      setLoadErr(apiError(e).message);
    }
  }, [id]);

  // initial load + config + resume an existing ACTIVE hold for this event (e.g. after page refresh)
  useEffect(() => {
    refresh();
    api.config()
      .then((c) => { if (c?.max_seats_per_hold > 0) setMaxPerHold(c.max_seats_per_hold); })
      .catch(() => {});
    api.myBookings().then((m) => {
      const h = m.holds.find((x) => x.event_id === id && x.status === "ACTIVE" && x.remaining_seconds > 0);
      if (h) setHold(h);
    }).catch(() => {});
  }, [id, refresh]);

  const cancelled = ev?.status === "CANCELLED";
  const past = ev ? new Date(ev.event_date) < new Date() : false;

  // live availability (stop polling once cancelled or past)
  useEffect(() => {
    if (cancelled || past) return;
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, [refresh, cancelled, past]);

  if (!ev) return <Page title="Event"><Alert>{loadErr || err}</Alert>{!(loadErr || err) && <Spinner />}</Page>;

  const maxSeats = Math.max(1, Math.min(maxPerHold, ev.available_seats));
  const selectedSeats = Math.min(seats, maxSeats);

  async function placeHold() {
    setBusy(true); setErr(""); setOk("");
    try {
      setHold(await api.createHold(id, selectedSeats));
      refresh();
    } catch (e) {
      const er = apiError(e);
      setErr(er.code === "INSUFFICIENT_SEATS" ? "Not enough seats left for that quantity." : er.message);
      refresh();
    } finally { setBusy(false); }
  }

  function onDone(r) {
    setHold(null);
    setErr("");
    setOk(
      r.type === "confirmed"
        ? `Booking confirmed${r.booking?.booking_number ? ` (ID ${r.booking.booking_number})` : ""}! See it under My bookings.`
        : "Hold cancelled and seats released."
    );
    refresh();
  }
  function onExpired() {
    setErr("Your hold expired and the seats were released.");
    setHold(null);
    refresh();
  }

  return (
    <Page title={ev.event_name} subtitle={`${ev.venue} · ${fmtDate(ev.event_date)}`}
      actions={<Link to="/events" className="text-sm text-indigo-600 underline">← All events</Link>}>
      <Alert>{loadErr}</Alert>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          {cancelled && <div className="mb-3"><Badge status="CANCELLED" /></div>}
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
          ) : cancelled ? (
            <div><Badge status="CANCELLED" /><p className="mt-2 text-sm text-slate-600">This event has been cancelled. New holds are closed.</p></div>
          ) : past ? (
            <p className="text-sm text-slate-600">This event has already taken place.</p>
          ) : ev.available_seats === 0 ? (
            <div><Badge status="EXPIRED" /><p className="mt-2 text-sm text-slate-600">Sold out right now. Held seats are released if not confirmed — check back soon.</p></div>
          ) : (
            <div className="space-y-3">
              <label className="block text-sm font-medium">Seats (max {maxPerHold} per hold)
                <select value={selectedSeats} onChange={(e) => setSeats(Number(e.target.value))}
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
