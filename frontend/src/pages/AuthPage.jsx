import { useEffect, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api, apiError } from "../services/api.js";
import { Alert, Button, Card, Field } from "../components/ui.jsx";

export default function AuthPage({ mode, portal = "user" }) {
  const isRegister = mode === "register";
  const isAdminPortal = !isRegister && portal === "admin";
  const { user, login, adminLogin, register } = useAuth();
  const nav = useNavigate();
  const [f, setF] = useState({ name: "", email: "", password: "", role: "USER" });
  const [allowOrgSignup, setAllowOrgSignup] = useState(true);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setErr("");
  }, [mode, portal]);

  useEffect(() => {
    if (!isRegister) return;
    api.config()
      .then((c) => {
        if (c && c.allow_organizer_signup === false) {
          setAllowOrgSignup(false);
          setF((prev) => ({ ...prev, role: "USER" }));
        }
      })
      .catch(() => {});
  }, [isRegister]);

  if (user) return <Navigate to={user.role === "ORGANIZER" ? "/admin" : "/"} replace />;

  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    setErr("");
    if (isRegister && !f.name.trim()) return setErr("Please enter your name.");
    if (!/^\S+@\S+\.\S+$/.test(f.email)) return setErr("Please enter a valid email address.");
    if (isRegister && f.password.length < 8) return setErr("Password must be at least 8 characters.");
    setBusy(true);
    try {
      if (isRegister) {
        const signedIn = await register({ name: f.name.trim(), email: f.email, password: f.password, role: f.role });
        nav(signedIn.role === "ORGANIZER" ? "/admin" : "/");
      } else if (isAdminPortal) {
        await adminLogin({ email: f.email, password: f.password });
        nav("/admin");
      } else {
        await login({ email: f.email, password: f.password, portal: "USER" });
        nav("/");
      }
    } catch (e2) {
      setErr(apiError(e2).message);
    } finally { setBusy(false); }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-indigo-50 to-slate-100 p-4">
      <Card className="w-full max-w-md p-6">
        <h1 className="mb-1 text-2xl font-bold text-indigo-600">SeatSure</h1>
        {!isRegister && (
          <div className="mb-4 grid grid-cols-2 gap-1 rounded-lg bg-slate-100 p-1 text-center text-sm font-medium">
            <Link
              to="/login"
              className={`rounded-md py-1.5 transition ${!isAdminPortal ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
            >
              User Login
            </Link>
            <Link
              to="/admin/login"
              className={`rounded-md py-1.5 transition ${isAdminPortal ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
            >
              Admin Login
            </Link>
          </div>
        )}
        <p className="mb-5 text-sm text-slate-500">
          {isRegister
            ? "Create your account to book and manage seats"
            : isAdminPortal
            ? "Organizer / Admin portal — manage events, attendees, and inventory"
            : "Sign in to browse events, book seats, and cancel bookings"}
        </p>
        <Alert>{err}</Alert>
        <form onSubmit={submit} className="space-y-4" noValidate>
          {isRegister && <Field label="Name" value={f.name} onChange={set("name")} autoComplete="name" />}
          <Field label="Email" type="email" value={f.email} onChange={set("email")} autoComplete="email" />
          <Field
            label={isRegister ? "Password (min 8 characters)" : "Password"}
            type="password" value={f.password} onChange={set("password")}
            autoComplete={isRegister ? "new-password" : "current-password"}
          />
          {isRegister && allowOrgSignup && (
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-slate-700">I want to…</span>
              <select value={f.role} onChange={set("role")} className="w-full rounded-lg border border-slate-300 px-3 py-2">
                <option value="USER">Book events</option>
                <option value="ORGANIZER">Organize events (and book)</option>
              </select>
            </label>
          )}
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? "Please wait…" : isRegister ? "Create account" : isAdminPortal ? "Sign in as Admin" : "Sign in"}
          </Button>
        </form>
        <p className="mt-4 text-center text-sm text-slate-600">
          {isRegister ? (
            <>Already registered? <Link className="text-indigo-600 underline" to="/login">User sign in</Link></>
          ) : isAdminPortal ? (
            <>Booking seats as a user? <Link className="text-indigo-600 underline" to="/login">Go to User Login</Link></>
          ) : (
            <>New here? <Link className="text-indigo-600 underline" to="/register">Create an account</Link></>
          )}
        </p>
      </Card>
    </div>
  );
}
