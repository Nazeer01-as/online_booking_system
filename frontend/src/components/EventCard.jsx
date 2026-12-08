import { Link } from "react-router-dom";
import { AvailabilityBar, Badge, Card } from "./ui.jsx";
import { fmtDate } from "../utils/format.js";

export default function EventCard({ ev }) {
  const cancelled = ev.status === "CANCELLED";
  const soldOut = !cancelled && ev.available_seats === 0;
  return (
    <Link to={`/events/${ev.id}`} className="block">
      <Card className="h-full transition hover:border-indigo-300 hover:shadow-md">
        <div className="mb-1 flex items-start justify-between gap-2">
          <h3 className="font-semibold">{ev.event_name}</h3>
          {cancelled ? <Badge status="CANCELLED" /> : soldOut && <Badge status="EXPIRED" />}
        </div>
        <p className="mb-3 line-clamp-2 text-sm text-slate-600">{ev.description || "No description"}</p>
        <p className="text-sm text-slate-700">📍 {ev.venue}</p>
        <p className="mb-3 text-sm text-slate-700">🗓 {fmtDate(ev.event_date)}</p>
        <AvailabilityBar available={ev.available_seats} capacity={ev.capacity} />
        {cancelled ? (
          <p className="mt-2 text-xs font-semibold text-red-600">Event cancelled</p>
        ) : soldOut && (
          <p className="mt-2 text-xs font-semibold text-red-600">Fully booked or held</p>
        )}
      </Card>
    </Link>
  );
}
