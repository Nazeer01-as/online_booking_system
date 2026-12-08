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
  const [err, setErr] = useState("");
  useEffect(() => {
    api.summary().then((d) => { setS(d); setErr(""); }).catch((e) => setErr(apiError(e).message));
  }, []);
  return (
    <Page title={`Welcome, ${user.name}`} subtitle="Your booking overview">
      <Alert>{err}</Alert>
      {!s && !err ? <Spinner /> : s && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Total events" value={s.total_events} to="/events" />
          <Stat label="Events with seats available" value={s.available_events} to="/events" />
          <Stat label="My active holds" value={s.my_active_holds} to="/my-bookings" />
          <Stat label="My confirmed bookings" value={s.my_confirmed_bookings} to="/my-bookings" />
        </div>
      )}
    </Page>
  );
}
