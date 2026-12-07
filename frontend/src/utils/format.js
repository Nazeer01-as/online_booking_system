export const fmtDate = (iso) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** One idempotency key per hold, persisted so a retry/refresh re-uses it (never mints a second). */
export function idempotencyKeyFor(holdId) {
  const k = `seatsure.idem.${holdId}`;
  let v = sessionStorage.getItem(k);
  if (!v) {
    v = crypto.randomUUID();
    sessionStorage.setItem(k, v);
  }
  return v;
}
