import { Navigate, Route, Routes } from "react-router-dom";
import ProtectedRoute from "./components/ProtectedRoute.jsx";
import AuthPage from "./pages/AuthPage.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Events from "./pages/Events.jsx";
import EventDetail from "./pages/EventDetail.jsx";
import MyBookings from "./pages/MyBookings.jsx";
import Organizer from "./pages/Organizer.jsx";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<AuthPage mode="login" portal="user" />} />
      <Route path="/admin/login" element={<AuthPage mode="login" portal="admin" />} />
      <Route path="/register" element={<AuthPage mode="register" portal="user" />} />
      <Route element={<ProtectedRoute />}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/events" element={<Events />} />
        <Route path="/events/:id" element={<EventDetail />} />
        <Route path="/my-bookings" element={<MyBookings />} />
      </Route>
      <Route element={<ProtectedRoute role="ORGANIZER" />}>
        <Route path="/admin" element={<Organizer />} />
        <Route path="/organizer" element={<Organizer />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
