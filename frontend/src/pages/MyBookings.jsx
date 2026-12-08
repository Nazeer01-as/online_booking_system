import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, apiError } from "../services/api.js";
import HoldPanel from "../components/HoldPanel.jsx";
import { Alert, Badge, Button, Card, Page, Spinner } from "../components/ui.jsx";
import { fmtDate } from "../utils/format.js";

const Section = ({ title, count, children }) => (
  <section className="mb-8">
    <h2 className="mb-3 text-lg font-semibold">{title} <span className="text-sm font-normal text-slate-500">({count})</span></h2>
    {count === 0 ? <p className="text-sm text-slate-500">Nothing here.</p> : <div className="grid gap-3 md:grid-cols-2">{children}</div>}
  </section>
);

const Row = ({ label, value }) => (
  <div className="flex justify-between gap-2 text-xs text-slate-600"><span>{label}</span><span className="break-all text-right font-mono">{value}</span></div>
);

export default function MyBookings() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(() => {
    api.myBookings().then((d) => { setData(d); setErr(""); }).catch((e) => setErr(apiError(e).message));
  }, []);
  useEffect(load, [load]);

  async function cancelBooking(id) {
    if (!confirm("Cancel this booking? Your seats will be released.")) return;
    setBusyId(id); setMsg(""); setErr("");
    try { await api.cancelBooking(id); setMsg("Booking cancelled."); load(); }
    catch (e) { setErr(apiError(e).message); }
    finally { setBusyId(null); }
  }

  if (!data) return <Page title="My bookings"><Alert>{err}</Alert>{!err && <Spinner />}</Page>;

  const activeHolds = data.holds.filter((h) => h.status === "ACTIVE" && h.remaining_seconds > 0);
  const expired = data.holds.filter((h) => h.status === "EXPIRED");
  const confirmed = data.bookings.filter((b) => b.status === "CONFIRMED");
  const cancelledBookings = data.bookings.filter((b) => b.status === "CANCELLED");
  const cancelledHolds = data.holds.filter((h) => h.status === "CANCELLED");

  return (
    <Page title="My bookings" subtitle="Holds, confirmed bookings and history">
      <Alert>{err}</Alert>
      <Alert kind="success">{msg}</Alert>

      <Section title="Active holds" count={activeHolds.length}>
        {activeHolds.map((h) => (
          <Card key={h.hold_id}>
            <Link to={`/events/${h.event_id}`} className="mb-1 block font-semibold text-indigo-700 hover:underline">{h.event_name}</Link>
            <p className="mb-2 text-xs text-slate-500">{h.venue} · {fmtDate(h.event_date)}</p>
            <HoldPanel hold={h} onDone={(r) => { setMsg(r.type === "confirmed" ? "Booking confirmed!" : "Hold cancelled."); load(); }} onExpired={load} />
            <div className="mt-3"><Row label="Hold ID" value={h.hold_id} /><Row label="Expires" value={fmtDate(h.expires_at)} /></div>
          </Card>
        ))}
      </Section>

      <Section title="Confirmed bookings" count={confirmed.length}>
        {confirmed.map((b) => (
          <Card key={b.booking_id}>
            <div className="mb-1 flex items-center justify-between gap-2">
              <Link to={`/events/${b.event_id}`} className="font-semibold text-indigo-700 hover:underline">{b.event_name}</Link>
              <div className="flex items-center gap-1.5">
                {b.event_status === "CANCELLED" && <span className="rounded-full bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-700">Event cancelled</span>}
                <Badge status={b.status} />
              </div>
            </div>
            <p className="mb-2 text-xs text-slate-500">{b.venue} · {fmtDate(b.event_date)}</p>
            <Row label="Seats" value={b.seat_count} /><Row label="Booking ID" value={b.booking_number ?? b.booking_id} /><Row label="Booked" value={fmtDate(b.created_at)} />
            <Button variant="danger" className="mt-3" disabled={busyId === b.booking_id} onClick={() => cancelBooking(b.booking_id)}>Cancel booking</Button>
          </Card>
        ))}
      </Section>

      <Section title="Expired reservations" count={expired.length}>
        {expired.map((h) => (
          <Card key={h.hold_id}>
            <div className="mb-1 flex items-center justify-between gap-2"><h3 className="font-semibold">{h.event_name}</h3><Badge status={h.status} /></div>
            <p className="mb-2 text-xs text-slate-500">{h.venue} · {fmtDate(h.event_date)}</p>
            <Row label="Seats" value={h.seat_count} /><Row label="Hold ID" value={h.hold_id} /><Row label="Expired at" value={fmtDate(h.expires_at)} />
          </Card>
        ))}
      </Section>

      <Section title="Cancelled" count={cancelledBookings.length + cancelledHolds.length}>
        {cancelledBookings.map((b) => (
          <Card key={b.booking_id}>
            <div className="mb-1 flex items-center justify-between gap-2"><h3 className="font-semibold">{b.event_name}</h3><Badge status={b.status} /></div>
            <p className="mb-2 text-xs text-slate-500">{b.venue} · {fmtDate(b.event_date)}</p>
            <Row label="Booking ID" value={b.booking_number ?? b.booking_id} /><Row label="Seats" value={b.seat_count} /><Row label="Booked" value={fmtDate(b.created_at)} />
          </Card>
        ))}
        {cancelledHolds.map((h) => (
          <Card key={h.hold_id}>
            <div className="mb-1 flex items-center justify-between gap-2"><h3 className="font-semibold">{h.event_name}</h3><Badge status={h.status} /></div>
            <p className="mb-2 text-xs text-slate-500">{h.venue} · {fmtDate(h.event_date)}</p>
            <Row label="Hold" value={h.hold_id} /><Row label="Seats" value={h.seat_count} /><Row label="Created" value={fmtDate(h.created_at)} />
          </Card>
        ))}
      </Section>
    </Page>
  );
}
