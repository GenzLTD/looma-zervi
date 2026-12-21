import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { ApiError } from "@looma/shared-core";
import { useAdminAuth } from "../auth/AdminAuthProvider";
import { AccessDeniedCard } from "./AccessDeniedPage";

export function LoginPage() {
  const { status, login } = useAdminAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (status === "ready") return <Navigate to="/" replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      navigate("/", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(String(err.body?.message || err.body?.error || err.message));
      } else {
        setError(err instanceof Error ? err.message : "管理员登录失败");
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (status === "denied") {
    return <AccessDeniedCard />;
  }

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
          <h1>管理员登录</h1>
          <p>这个站点只接待管理员，不开放注册与普通用户工作台。</p>
        </div>

        <form onSubmit={submit} className="admin-login__form">
          <label>
            <span>邮箱</span>
            <input
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="admin@example.com"
              required
            />
          </label>
          <label>
            <span>密码</span>
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="••••••••"
              required
            />
          </label>
          {error && <p className="admin-login__error">{error}</p>}
          <button type="submit" disabled={submitting}>
            {submitting ? "校验中…" : "进入管理台"}
          </button>
        </form>

        <p className="admin-login__foot">
          后端门禁仍以 AdminConsoleGuard / _require_admin 为准；这里只是独立外壳的入口。
        </p>
      </div>
    </div>
  );
}
