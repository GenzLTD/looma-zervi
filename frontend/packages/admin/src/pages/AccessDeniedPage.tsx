import { useAdminAuth } from "../auth/AdminAuthProvider";

export function AccessDeniedCard() {
  const { user, logout } = useAdminAuth();

  return (
    <div className="admin-login">
      <div className="admin-login__panel">
        <div className="admin-login__brand">
          <div className="admin-brand__mark">L</div>
          <div>
            <p className="admin-brand__name">LOOMA ADMIN</p>
            <p className="admin-brand__sub">独立管理控制台</p>
          </div>
        </div>
        <div className="admin-login__intro">
          <h1>无权访问</h1>
          <p>当前账号不是管理员，这个站点不开放普通用户工作台。</p>
        </div>
        {user && (
          <p className="admin-login__foot">
            已识别账号：{user.email || user.name} · role={user.role}
          </p>
        )}
        <button type="button" className="admin-login__button" onClick={logout}>
          退出并使用管理员账号登录
        </button>
      </div>
    </div>
  );
}

export function AccessDeniedPage() {
  return <AccessDeniedCard />;
}
