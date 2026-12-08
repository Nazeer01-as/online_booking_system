import { useEffect, useState } from "react";
import { api, apiError } from "../services/api.js";
import EventCard from "../components/EventCard.jsx";
import { Alert, Button, Page, Spinner } from "../components/ui.jsx";

const PAGE_SIZE = 50;

export default function Events() {
  const [events, setEvents] = useState(null);
  const [search, setSearch] = useState("");
  const [availableOnly, setAvailableOnly] = useState(false);
  const [upcomingOnly, setUpcomingOnly] = useState(true);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(() => {
      api.events({
        search: search || undefined,
        available_only: availableOnly,
        upcoming_only: upcomingOnly,
        limit: PAGE_SIZE,
        offset: 0,
      })
        .then((d) => {
          if (cancelled) return;
          setEvents(d);
          setHasMore(d.length === PAGE_SIZE);
          setErr("");
        })
        .catch((e) => { if (!cancelled) setErr(apiError(e).message); });
    }, 250); // debounce typing
    return () => { cancelled = true; clearTimeout(t); };
  }, [search, availableOnly, upcomingOnly]);

  async function loadMore() {
    if (!events || loadingMore) return;
    setLoadingMore(true);
    try {
      const next = await api.events({
        search: search || undefined,
        available_only: availableOnly,
        upcoming_only: upcomingOnly,
        limit: PAGE_SIZE,
        offset: events.length,
      });
      setEvents((prev) => [...(prev || []), ...next]);
      setHasMore(next.length === PAGE_SIZE);
      setErr("");
    } catch (e) {
      setErr(apiError(e).message);
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <Page title="Browse events" subtitle="Seats are limited — hold them while you decide">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <input
          value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, venue, description…"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm sm:max-w-sm"
        />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={availableOnly} onChange={(e) => setAvailableOnly(e.target.checked)} /> Seats available
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={upcomingOnly} onChange={(e) => setUpcomingOnly(e.target.checked)} /> Upcoming only
        </label>
      </div>
      <Alert>{err}</Alert>
      {!events ? <Spinner /> : events.length === 0 ? (
        <p className="py-10 text-center text-slate-500">No events match your filters.</p>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {events.map((ev) => <EventCard key={ev.id} ev={ev} />)}
          </div>
          {hasMore && (
            <div className="mt-6 flex justify-center">
              <Button variant="ghost" onClick={loadMore} disabled={loadingMore}>
                {loadingMore ? "Loading…" : "Load more"}
              </Button>
            </div>
          )}
        </>
      )}
    </Page>
  );
}
