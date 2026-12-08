import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, apiError } from "../services/api.js";
import { Alert, AvailabilityBar, Badge, Button, Card, Field, Page, Spinner } from "../components/ui.jsx";
import { fmtDate, toDatetimeLocal } from "../utils/format.js";

const blank = { event_name: "", description: "", venue: "", event_date: "", capacity: 50 };

function EditEventForm({ ev, onSaved, onCancel, setErr, setMsg }) {
  const [form, setForm] = useState({
    event_name: ev.event_name,
    venue: ev.venue,
    event_date: toDatetimeLocal(ev.event_date),
    capacity: ev.capacity,
    description: ev.description || "",
  });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  async function save(e) {
    e.preventDefault();
    setErr("");
    setMsg("");
    if (!form.event_name.trim() || !form.venue.trim() || !form.event_date) {
      return setErr("Name, venue and date are required.");
    }
    if (!(Number(form.capacity) > 0)) {
      return setErr("Capacity must be greater than zero.");
    }
    setBusy(true);
    try {
      await api.updateEvent(ev.id, {
        event_name: form.event_name.trim(),
        venue: form.venue.trim(),
        event_date: new Date(form.event_date).toISOString(),
        capacity: Number(form.capacity),
        description: form.description,
      });
      setMsg(`Updated ${form.event_name.trim()}.`);
      onSaved();
    } catch (e2) {
      setErr(apiError(e2).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="mt-3 space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3" noValidate>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Event name" value={form.event_name} onChange={set("event_name")} />
        <Field label="Venue" value={form.venue} onChange={set("venue")} />
        <Field label="Date & time" type="datetime-local" value={form.event_date} onChange={set("event_date")} />
        <Field label="Capacity" type="number" min="1" value={form.capacity} onChange={set("capacity")} />
      </div>
      <label className="block text-sm">
        <span className="mb-1 block font-medium text-slate-700">Description</span>
        <textarea rows="2" value={form.description} onChange={set("description")} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2" />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save changes"}</Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

function EventRow({ ev, recon, onChanged, setMsg, setErr }) {
  const [cap, setCap] = useState(ev.capacity);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [showAttendees, setShowAttendees] = useState(false);
  const [attendees, setAttendees] = useState(null);
  const [attFilter, setAttFilter] = useState("");
  const [attLoading, setAttLoading] = useState(false);
  const cancelled = ev.status === "CANCELLED";

  useEffect(() => { setCap(ev.capacity); }, [ev.capacity]);

  async function saveCap() {
    setBusy(true); setErr(""); setMsg("");
    try { await api.updateEvent(ev.id, { capacity: Number(cap) }); setMsg(`Capacity updated for ${ev.event_name}.`); onChanged(); }
    catch (e) { setErr(apiError(e).message); setCap(ev.capacity); }
    finally { setBusy(false); }
  }

  async function cancelEvent() {
    if (!confirm(`Cancel "${ev.event_name}"? Active holds will be released and new holds blocked. Existing confirmed bookings will remain.`)) return;
    setBusy(true); setErr(""); setMsg("");
    try {
      await api.cancelEvent(ev.id);
      setEditing(false);
      setMsg(`Cancelled ${ev.event_name}. Active holds were released and new holds are blocked.`);
      onChanged();
    } catch (e) { setErr(apiError(e).message); }
    finally { setBusy(false); }
  }

  async function toggleAttendees() {
    if (showAttendees) {
      setShowAttendees(false);
      return;
    }
    setShowAttendees(true);
    setAttLoading(true);
    try {
      setAttendees(await api.eventBookings(ev.id, { limit: 500 }));
    } catch (e) {
      setErr(apiError(e).message);
      setShowAttendees(false);
    } finally {
      setAttLoading(false);
    }
  }

  async function repair() {
    if (!confirm("Recompute this event's available seats from the booking records?")) return;
    setBusy(true); setErr(""); setMsg("");
    try { const r = await api.reconcile(ev.id); setMsg(r.changed ? `Counter repaired: ${r.before} → ${r.after}.` : "Already consistent."); onChanged(); }
    catch (e) { setErr(apiError(e).message); }
    finally { setBusy(false); }
  }

  return (
    <Card>
      <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Link to={`/events/${ev.id}`} className="font-semibold text-indigo-700 hover:underline">{ev.event_name}</Link>
            {cancelled && <Badge status="CANCELLED" />}
          </div>
          <p className="text-xs text-slate-500">{ev.venue} · {fmtDate(ev.event_date)}</p>
        </div>
        {recon && (recon.consistent
          ? <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-800">Inventory consistent</span>
          : <span className="rounded-full bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-700">Discrepancy {recon.discrepancy > 0 ? "+" : ""}{recon.discrepancy}</span>)}
      </div>
      <AvailabilityBar available={ev.available_seats} capacity={ev.capacity} />
      <dl className="my-3 grid grid-cols-4 gap-2 text-center text-sm">
        <div><dt className="text-xs text-slate-500">Capacity</dt><dd className="font-bold">{ev.capacity}</dd></div>
        <div><dt className="text-xs text-slate-500">Available</dt><dd className="font-bold">{ev.available_seats}</dd></div>
        <div><dt className="text-xs text-slate-500">Active holds</dt><dd className="font-bold">{ev.active_held_seats}</dd></div>
        <div><dt className="text-xs text-slate-500">Confirmed</dt><dd className="font-bold">{ev.confirmed_booked_seats}</dd></div>
      </dl>
      <div className="flex flex-wrap items-end gap-2">
        {!cancelled && (
          <>
            <label className="text-xs text-slate-600">Capacity
              <input type="number" min="1" value={cap} onChange={(e) => setCap(e.target.value)} className="ml-2 w-24 rounded-lg border border-slate-300 px-2 py-1 text-sm" />
            </label>
            <Button variant="ghost" disabled={busy || Number(cap) === ev.capacity || Number(cap) < 1} onClick={saveCap}>Save</Button>
            <Button variant="ghost" disabled={busy} onClick={() => setEditing((v) => !v)}>{editing ? "Close edit" : "Edit"}</Button>
          </>
        )}
        <Button variant="ghost" disabled={busy} onClick={toggleAttendees}>{showAttendees ? "Hide attendees" : "Attendees"}</Button>
        {!cancelled && <Button variant="danger" disabled={busy} onClick={cancelEvent}>Cancel event</Button>}
        {recon && !recon.consistent && <Button variant="danger" disabled={busy} onClick={repair}>Reconcile</Button>}
      </div>
      {editing && !cancelled && (
        <EditEventForm ev={ev} onSaved={() => { setEditing(false); onChanged(); }} onCancel={() => setEditing(false)} setErr={setErr} setMsg={setMsg} />
      )}
      {showAttendees && (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">
              Attendees ({ev.confirmed_booked_seats} confirmed seat{ev.confirmed_booked_seats === 1 ? "" : "s"})
            </h3>
            <div className="flex items-center gap-2">
              {attendees && attendees.length > 0 && (
                <input
                  value={attFilter}
                  onChange={(e) => setAttFilter(e.target.value)}
                  placeholder="Filter name or email…"
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                />
              )}
              <button type="button" onClick={async () => {
                setAttLoading(true);
                try { setAttendees(await api.eventBookings(ev.id, { limit: 500 })); }
                catch (e) { setErr(apiError(e).message); }
                finally { setAttLoading(false); }
              }} className="text-xs text-indigo-600 underline">Refresh</button>
            </div>
          </div>
          {attLoading ? <p className="text-xs text-slate-500">Loading attendees…</p>
            : !attendees || attendees.length === 0 ? <p className="text-xs text-slate-500">No bookings yet.</p>
            : (() => {
              const q = attFilter.trim().toLowerCase();
              const filtered = q
                ? attendees.filter((b) =>
                    b.attendee_name.toLowerCase().includes(q) || b.attendee_email.toLowerCase().includes(q)
                  )
                : attendees;
              return filtered.length === 0 ? (
                <p className="text-xs text-slate-500">No attendees match "{attFilter}".</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="py-1 pr-3">Name</th>
                        <th className="py-1 pr-3">Email</th>
                        <th className="py-1 pr-3">Seats</th>
                        <th className="py-1 pr-3">Status</th>
                        <th className="py-1">Booked</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filtered.map((b) => (
                        <tr key={b.booking_id} className="border-b border-slate-100 last:border-0">
                          <td className="py-1.5 pr-3 font-medium">{b.attendee_name}</td>
                          <td className="py-1.5 pr-3 text-slate-600">{b.attendee_email}</td>
                          <td className="py-1.5 pr-3">{b.seat_count}</td>
                          <td className="py-1.5 pr-3"><Badge status={b.status} /></td>
                          <td className="py-1.5 text-slate-500">{fmtDate(b.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              );
            })()}
        </div>
      )}
    </Card>
  );
}

export default function Organizer() {
  const [events, setEvents] = useState(null);
  const [recon, setRecon] = useState({});
  const [form, setForm] = useState(blank);
  const [loadErr, setLoadErr] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [evs, rec] = await Promise.all([api.events({ mine: true, limit: 200 }), api.reconciliation()]);
      setEvents(evs);
      setRecon(Object.fromEntries(rec.map((r) => [r.event_id, r])));
      setLoadErr("");
    } catch (e) { setLoadErr(apiError(e).message); }
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, [load]);

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  async function create(e) {
    e.preventDefault(); setErr(""); setMsg("");
    if (!form.event_name.trim() || !form.venue.trim() || !form.event_date) return setErr("Name, venue and date are required.");
    if (!(Number(form.capacity) > 0)) return setErr("Capacity must be greater than zero.");
    setBusy(true);
    try {
      await api.createEvent({
        event_name: form.event_name.trim(), description: form.description, venue: form.venue.trim(),
        event_date: new Date(form.event_date).toISOString(), capacity: Number(form.capacity),
      });
      setForm(blank); setMsg("Event created."); load();
    } catch (e2) { setErr(apiError(e2).message); }
    finally { setBusy(false); }
  }

  return (
    <Page title="Admin · Event Management" subtitle="Create, edit, cancel events, view attendees, and monitor live inventory">
      <Alert>{loadErr}</Alert>
      <Alert>{err}</Alert>
      <Alert kind="success">{msg}</Alert>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="h-fit">
          <h2 className="mb-3 font-semibold">Create event</h2>
          <form onSubmit={create} className="space-y-3" noValidate>
            <Field label="Event name" value={form.event_name} onChange={set("event_name")} />
            <Field label="Venue" value={form.venue} onChange={set("venue")} />
            <Field label="Date & time" type="datetime-local" value={form.event_date} onChange={set("event_date")} />
            <Field label="Capacity" type="number" min="1" value={form.capacity} onChange={set("capacity")} />
            <label className="block text-sm"><span className="mb-1 block font-medium text-slate-700">Description</span>
              <textarea rows="3" value={form.description} onChange={set("description")} className="w-full rounded-lg border border-slate-300 px-3 py-2" />
            </label>
            <Button type="submit" disabled={busy} className="w-full">{busy ? "Creating…" : "Create event"}</Button>
          </form>
        </Card>
        <div className="space-y-4 lg:col-span-2">
          <h2 className="font-semibold">Your events</h2>
          {!events ? <Spinner /> : events.length === 0 ? <p className="text-sm text-slate-500">No events yet.</p>
            : events.map((ev) => <EventRow key={ev.id} ev={ev} recon={recon[ev.id]} onChanged={load} setMsg={setMsg} setErr={setErr} />)}
        </div>
      </div>
    </Page>
  );
}
