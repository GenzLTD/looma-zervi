/**
 * 管理台整站门禁。未登录去登录页；已登录但不是管理员，停在拒绝页。
 */
import { ReactNode, useEffect, useState } from "react";
import { Navigate, Outlet } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { isAdmin } from "@looma/shared-core";
import { useSaasAuthStore } from "./authStore";

export function AdminConsoleGuard({ children }: { children?: ReactNode }) {
  const { t } = useTranslation();
  const { token, user, isAuthenticated, fetchProfile, logout } = useSaasAuthStore();
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    if (!token) {
      setChecked(true);
      return;
    }
    let cancelled = false;
    fetchProfile()
      .catch(() => logout())
      .finally(() => {
        if (!cancelled) setChecked(true);
      });
    return () => {
      cancelled = true;
    };
  }, [token, fetchProfile, logout]);

  if (!token) {
    return <Navigate to="/login" replace />;
  }

  if (!checked || (token && !isAuthenticated && !user)) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <p style={{ color: "var(--color-text-secondary)" }}>{t("auth.validating")}</p>
      </div>
    );
  }

  if (!isAdmin(user?.role)) {
    return (
      <div className="min-h-screen flex items-center justify-center px-6">
        <div className="max-w-md text-center">
          <h1 className="text-xl font-bold mb-2" style={{ color: "var(--color-text-primary)" }}>
            {t("auth.adminOnly")}
          </h1>
          <p className="text-sm" style={{ color: "var(--color-text-muted)" }}>
            {t("auth.adminOnlyHint")}
          </p>
        </div>
      </div>
    );
  }

  return children ? <>{children}</> : <Outlet />;
}
