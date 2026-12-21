import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { useAdminAuth } from "./auth/AdminAuthProvider";
import { AdminShell } from "./layout/AdminShell";
import { LoginPage } from "./pages/LoginPage";
import { AccessDeniedPage } from "./pages/AccessDeniedPage";
import { OverviewPage } from "./pages/OverviewPage";
import { OperationsPage } from "./pages/OperationsPage";
import { SystemPage } from "./pages/SystemPage";
import { UsersPage } from "./pages/UsersPage";
import { AuditLogPage } from "./pages/AuditLogPage";
import { PlaceholderPage } from "./pages/PlaceholderPage";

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
            <Route
              path="/support"
              element={
                <PlaceholderPage
                  title="客服工单台"
                  description="P0 先把独立入口搭好；P1 接入工单、用户上下文与处理状态。"
                  capabilities={["工单队列", "用户上下文", "处理轨迹", "SLA 状态"]}
                  endpoints={["GET /v1/admin/support/tickets", "POST /v1/admin/support/tickets/:id/reply"]}
                />
              }
            />
            <Route path="/users" element={<UsersPage />} />
            <Route
              path="/business"
              element={
                <PlaceholderPage
                  title="业务对象管理"
                  description="P0 显示现有统计口径；P1 接入企业、职位、招聘会、投递与报告的运营管理。"
                  capabilities={["企业", "职位", "招聘会", "投递/报告"]}
                  endpoints={["GET /v1/admin/companies", "GET /v1/admin/jobs", "GET /v1/admin/fairs"]}
                />
              }
            />
            <Route path="/system" element={<SystemPage />} />
            <Route path="/audit" element={<AuditLogPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
