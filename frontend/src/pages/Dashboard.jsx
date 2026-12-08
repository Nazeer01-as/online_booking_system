import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, apiError } from "../services/api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { Alert, Card, Page, Spinner } from "../components/ui.jsx";

const Stat = ({ label, value, to }) => (
  <Link to={to}>
    <Card className="transition hover:border-indigo-300">
      <p className="text-sm text-slate-500">{label}</p>
      <p className="mt-1 text-3xl font-bold">{value}</p>
    </Card>
  </Link>
);

export default function Dashboard() {
  const { user } = useAuth();
  const [s, setS] = useState(null);
  const [adminStats, setAdminStats] = useState(null);
  const [err, setErr] = useState("");
  const isAdmin = user?.role === "ORGANIZER";

  useEffect(() => {
    api.summary().then((d) => { setS(d); setErr(""); }).catch((e) => setErr(apiError(e).message));
    if (isAdmin) {
      Promise.all([api.events({ mine: true, limit: 200 }), api.reconciliation()])
        .then(([evs, rec]) => {
          const totalBooked = evs.reduce((acc, e) => acc + e.confirmed_booked_seats, 0);
          const discrepancies = rec.filter((r) => !r.consistent).length;
          setAdminStats({ events: evs.length, totalBooked, discrepancies });
        })
        .catch(() => {});
    }
  }, [isAdmin]);

  return (
    <Page title={`Welcome, ${user.name}`} subtitle="Your booking overview">
      <Alert>{err}</Alert>
      {!s && !err ? <Spinner /> : s && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Total events" value={s.total_events} to="/events" />
            <Stat label="Events with seats available" value={s.available_events} to="/events" />
            <Stat label="My active holds" value={s.my_active_holds} to="/my-bookings" />
            <Stat label="My confirmed bookings" value={s.my_confirmed_bookings} to="/my-bookings" />
          </div>
          {isAdmin && adminStats && (
            <Card className="flex flex-wrap items-center justify-between gap-4 border-indigo-200 bg-indigo-50/50">
              <div className="flex flex-wrap gap-6 text-sm">
                <div><span className="text-slate-500">My events:</span> <strong className="text-slate-900">{adminStats.events}</strong></div>
                <div><span className="text-slate-500">Confirmed attendee seats:</span> <strong className="text-slate-900">{adminStats.totalBooked}</strong></div>
                <div>
                  <span className="text-slate-500">Inventory check:</span>{" "}
                  <strong className={adminStats.discrepancies === 0 ? "text-emerald-700" : "text-red-700"}>
                    {adminStats.discrepancies === 0 ? "All consistent" : `${adminStats.discrepancies} discrepancy`}
                  </strong>
                </div>
              </div>
              <Link to="/admin" className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700">
                Open Admin Portal →
              </Link>
            </Card>
          )}
        </div>
      )}
    </Page>
  );
}
