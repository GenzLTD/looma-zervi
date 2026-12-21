import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAdminAuth } from "../auth/AdminAuthProvider";
import { Pill } from "../components/AdminUi";

const NAV_GROUPS = [
  {
    label: "控制台",
    items: [{ to: "/", label: "运营总览", hint: "真相摘要", icon: "◈" }],
  },
  {
    label: "运营与服务",
    items: [
      { to: "/operations", label: "运营真相源", hint: "漏斗 / 叙事", icon: "▤" },
      { to: "/support", label: "客服工单台", hint: "P1 接入", icon: "◎" },
    ],
  },
  {
    label: "管理对象",
    items: [
      { to: "/users", label: "用户与权限", hint: "P1 接入", icon: "♙" },
      { to: "/business", label: "业务对象", hint: "P1 接入", icon: "▦" },
    ],
  },
  {
    label: "系统",
    items: [
      { to: "/system", label: "系统运维", hint: "健康 / 模型", icon: "⌁" },
      { to: "/audit", label: "审计日志", hint: "P1 接入", icon: "≡" },
    ],
  },
] as const;

const SHELL_PREVIEW =
  import.meta.env.DEV && import.meta.env.VITE_ADMIN_SHELL_PREVIEW === "1";

const ROUTE_TITLES: Record<string, string> = {
  "/": "运营总览",
  "/operations": "运营真相源",
  "/support": "客服工单台",
  "/users": "用户与权限",
  "/business": "业务对象管理",
  "/system": "系统运维",
  "/audit": "审计日志",
};

export function AdminShell() {
  const { user, logout } = useAdminAuth();
  const location = useLocation();
  const currentTitle = ROUTE_TITLES[location.pathname] ?? "管理台";

  return (
    <div className="admin-shell">
      <aside className="admin-sidebar">
        <div className="admin-brand">
          <div className="admin-brand__mark">L</div>
          <div>
            <p className="admin-brand__name">LOOMA ADMIN</p>
            <p className="admin-brand__sub">独立管理控制台</p>
          </div>
        </div>

        <nav className="admin-nav">
          {NAV_GROUPS.map((group) => (
            <div className="admin-nav__group" key={group.label}>
              <p className="admin-nav__label">{group.label}</p>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === "/"}
                  className={({ isActive }) =>
                    `admin-nav__item${isActive ? " admin-nav__item--active" : ""}`
                  }
                >
                  <span className="admin-nav__icon">{item.icon}</span>
                  <span className="admin-nav__text">
                    <strong>{item.label}</strong>
                    <small>{item.hint}</small>
                  </span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="admin-sidebar__footer">
          <Pill tone="accent">P0 SHELL</Pill>
          <p>管理端静态包：admin/dist</p>
        </div>
      </aside>

      <div className="admin-main">
        <header className="admin-topbar">
          <div>
            <p className="admin-topbar__crumb">LOOMA / ADMIN / {currentTitle}</p>
            <h1>{currentTitle}</h1>
          </div>
          <div className="admin-topbar__right">
            {SHELL_PREVIEW && <Pill tone="warn">SHELL PREVIEW</Pill>}
            <Pill tone="good">后端同源 /v1</Pill>
            <div className="admin-account">
              <div>
                <strong>{user?.name || "管理员"}</strong>
                <small>{user?.email || "admin@looma"}</small>
              </div>
              <button type="button" onClick={logout} className="admin-logout">
                退出
              </button>
            </div>
          </div>
        </header>

        <main className="admin-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
