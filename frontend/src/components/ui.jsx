import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";

export function Navbar() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const isAdmin = user?.role === "ORGANIZER";
  const link = ({ isActive }) =>
    `rounded-md px-3 py-2 text-sm font-medium ${isActive ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:text-slate-900"}`;
  return (
    <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-2 px-4 py-2">
        <Link to={isAdmin ? "/admin" : "/"} className="mr-4 text-lg font-bold text-indigo-600">SeatSure</Link>
        <nav className="flex flex-1 flex-wrap items-center gap-1 max-sm:order-last max-sm:basis-full">
          {isAdmin && <NavLink to="/admin" className={link}>Admin</NavLink>}
          <NavLink to="/" end className={link}>Dashboard</NavLink>
          <NavLink to="/events" className={link}>Browse</NavLink>
          <NavLink to="/my-bookings" className={link}>My bookings</NavLink>
        </nav>
        <span className="hidden text-sm text-slate-500 sm:inline">{user?.name} · {isAdmin ? "admin" : "user"}</span>
        <button
          onClick={() => { logout(); nav(isAdmin ? "/admin/login" : "/login"); }}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 max-sm:ml-auto"
        >
          Sign out
        </button>
      </div>
    </header>
  );
}

export const Page = ({ title, subtitle, children, actions }) => (
  <main className="mx-auto max-w-6xl px-4 py-6">
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-bold">{title}</h1>
        {subtitle && <p className="text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions}
    </div>
    {children}
  </main>
);

export const Card = ({ className = "", children }) => (
  <div className={`rounded-xl border border-slate-200 bg-white p-4 shadow-sm ${className}`}>{children}</div>
);

export function Alert({ kind = "error", children }) {
  if (!children) return null;
  const cls = kind === "error" ? "border-red-200 bg-red-50 text-red-800"
    : kind === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : "border-amber-200 bg-amber-50 text-amber-800";
  return <div role="alert" className={`mb-4 rounded-lg border px-3 py-2 text-sm ${cls}`}>{children}</div>;
}

const BTN = {
  primary: "bg-indigo-600 text-white hover:bg-indigo-700 disabled:bg-indigo-300",
  success: "bg-emerald-600 text-white hover:bg-emerald-700 disabled:bg-emerald-300",
  danger: "bg-white text-red-600 border border-red-300 hover:bg-red-50 disabled:opacity-50",
  ghost: "bg-white text-slate-700 border border-slate-300 hover:bg-slate-100 disabled:opacity-50",
};
export const Button = ({ variant = "primary", className = "", ...p }) => (
  <button {...p} className={`rounded-lg px-4 py-2 text-sm font-semibold transition ${BTN[variant]} ${className}`} />
);

export const Field = ({ label, ...p }) => (
  <label className="block text-sm">
    <span className="mb-1 block font-medium text-slate-700">{label}</span>
    <input {...p} className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200" />
  </label>
);

const BADGE = {
  ACTIVE: "bg-amber-100 text-amber-800",
  CONFIRMED: "bg-emerald-100 text-emerald-800",
  EXPIRED: "bg-slate-200 text-slate-700",
  CANCELLED: "bg-red-100 text-red-700",
};
export const Badge = ({ status }) => (
  <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${BADGE[status] || ""}`}>{status}</span>
);

export const Spinner = () => <div className="py-10 text-center text-slate-500">Loading…</div>;

export function AvailabilityBar({ available, capacity }) {
  const pct = capacity ? Math.round((available / capacity) * 100) : 0;
  const color = pct > 50 ? "bg-emerald-500" : pct > 15 ? "bg-amber-500" : "bg-red-500";
  return (
    <div>
      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
        <div className={`h-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-1 text-xs text-slate-500">{available} of {capacity} seats available ({pct}%)</p>
    </div>
  );
}
