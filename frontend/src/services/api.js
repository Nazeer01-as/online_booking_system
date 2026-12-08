import axios from "axios";

const TOKEN_KEY = "seatsure.token";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

const http = axios.create({
  baseURL: (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, ""),
  timeout: 45000,
});

http.interceptors.request.use((cfg) => {
  const t = tokenStore.get();
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});

let onUnauthorized = () => {};
export const setUnauthorizedHandler = (fn) => (onUnauthorized = fn);

http.interceptors.response.use(
  (r) => r,
  (err) => {
    const url = err.config?.url || "";
    if (err.response?.status === 401 && !url.includes("/auth/")) onUnauthorized();
    return Promise.reject(err);
  }
);

/** Turn any axios error into { message, code, status } the UI can show. */
export function apiError(err) {
  const d = err.response?.data;
  if (d?.errors?.length) {
    return { status: 422, code: d.code, message: d.errors.map((e) => `${e.field}: ${e.message}`).join("; ") };
  }
  if (d?.detail) return { status: err.response.status, code: d.code, message: typeof d.detail === "string" ? d.detail : "Request failed" };
  if (err.response?.status === 429) return { status: 429, code: "RATE_LIMITED", message: "Too many requests. Please slow down." };
  return { status: 0, code: "NETWORK", message: "Cannot reach the server. Please try again." };
}

export const api = {
  register: (b) => http.post("/api/auth/register", b).then((r) => r.data),
  login: (b) => http.post("/api/auth/login", b).then((r) => r.data),
  adminLogin: (b) => http.post("/api/auth/admin/login", b).then((r) => r.data),
  me: () => http.get("/api/auth/me").then((r) => r.data),

  summary: () => http.get("/api/dashboard/summary").then((r) => r.data),
  config: () => http.get("/api/config").then((r) => r.data),
  events: (params) => http.get("/api/events", { params }).then((r) => r.data),
  event: (id) => http.get(`/api/events/${id}`).then((r) => r.data),
  availability: (id) => http.get(`/api/events/${id}/availability`).then((r) => r.data),
  createEvent: (b) => http.post("/api/events", b).then((r) => r.data),
  updateEvent: (id, b) => http.put(`/api/events/${id}`, b).then((r) => r.data),
  cancelEvent: (id) => http.post(`/api/events/${id}/cancel`).then((r) => r.data),
  eventBookings: (id, params) => http.get(`/api/events/${id}/bookings`, { params }).then((r) => r.data),

  createHold: (event_id, seat_count) => http.post("/api/holds", { event_id, seat_count }).then((r) => r.data),
  getHold: (id) => http.get(`/api/holds/${id}`).then((r) => r.data),
  cancelHold: (id) => http.delete(`/api/holds/${id}`).then((r) => r.data),
  confirmHold: (id, key) =>
    http.post(`/api/holds/${id}/confirm`, null, { headers: { "Idempotency-Key": key } }).then((r) => r.data),

  myBookings: () => http.get("/api/my-bookings").then((r) => r.data),
  cancelBooking: (id) => http.post(`/api/bookings/${id}/cancel`).then((r) => r.data),

  reconciliation: () => http.get("/api/admin/reconciliation").then((r) => r.data),
  reconcile: (id) => http.post(`/api/admin/reconciliation/${id}`).then((r) => r.data),
  adminBookings: (params) => http.get("/api/admin/bookings", { params }).then((r) => r.data),
};
