import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { useAdminAuth } from "./auth/AdminAuthProvider";
import { AdminShell } from "./layout/AdminShell";
import { LoginPage } from "./pages/LoginPage";
import { AccessDeniedPage } from "./pages/AccessDeniedPage";
import { OverviewPage } from "./pages/OverviewPage";
import { OperationsPage } from "./pages/OperationsPage";
import { SystemPage } from "./pages/SystemPage";
import { UsersPage } from "./pages/UsersPage";
import { BusinessObjectsPage } from "./pages/BusinessObjectsPage";
import { SupportTicketsPage } from "./pages/SupportTicketsPage";
import { AuditLogPage } from "./pages/AuditLogPage";

function BootScreen() {
  return (
    <div className="admin-boot">
      <div className="admin-boot__mark">LOOMA</div>
      <p>正在校验管理员会话…</p>
    </div>
  );
}

function RequireAdmin() {
  const { status } = useAdminAuth();
  const location = useLocation();

  if (status === "checking") return <BootScreen />;
  if (status === "guest") {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  if (status === "denied") return <AccessDeniedPage />;
  return <Outlet />;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAdmin />}>
          <Route element={<AdminShell />}>
            <Route index element={<OverviewPage />} />
            <Route path="/operations" element={<OperationsPage />} />
            <Route path="/support" element={<SupportTicketsPage />} />
            <Route path="/users" element={<UsersPage />} />
            <Route path="/business" element={<BusinessObjectsPage />} />
            <Route path="/system" element={<SystemPage />} />
            <Route path="/audit" element={<AuditLogPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
