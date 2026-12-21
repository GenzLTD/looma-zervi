import { Link } from "react-router-dom";
import { useAdminSnapshot } from "../api/useAdminSnapshot";
import { AdminCard, EmptyState, fmtNumber, Pill, StatTile } from "../components/AdminUi";

const QUICK_LINKS = [
  { to: "/operations", label: "查看运营真相源", desc: "漏斗、叙事、产品事件" },
  { to: "/users", label: "进入用户与权限", desc: "P1 接入检索与处置" },
  { to: "/support", label: "进入客服工单台", desc: "P1 接入工单队列" },
  { to: "/system", label: "查看系统运维", desc: "数据库、模型、进程" },
];

export function OverviewPage() {
  const { stats, health, loading, error, refresh } = useAdminSnapshot();

  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">OPERATIONS TRUTH SOURCE</p>
          <h2>运营总览</h2>
          <p>把管理员从用户端仪表盘里彻底拆出来：先看真实经营状态，再看产品埋点。</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone="accent">P0 独立外壳</Pill>
          <button type="button" className="admin-button" onClick={() => void refresh()} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
        </div>
      </div>

      {error && (
        <div className="admin-alert">
          <strong>后端数据未连接</strong>
          <span>{error}</span>
        </div>
      )}

      <div className="admin-stat-grid">
        <StatTile label="注册用户" value={fmtNumber(stats?.users.total)} hint="accounts" tone="accent" />
        <StatTile label="今日新增" value={fmtNumber(stats?.users.new_today)} hint="24h" tone="good" />
        <StatTile label="7 日新增" value={fmtNumber(stats?.users.new_this_week)} hint="weekly" tone="good" />
        <StatTile label="管理员" value={fmtNumber(stats?.users.by_role?.admin)} hint="admin role" />
        <StatTile label="在招职位" value={fmtNumber(stats?.activity.total_jobs)} hint="jobs" />
        <StatTile label="数据库" value={stats?.system.db_size_mb != null ? `${stats.system.db_size_mb} MB` : "—"} hint="sqlite" />
      </div>

      <div className="admin-two-col">
        <AdminCard title="经营快照" eyebrow="BUSINESS SNAPSHOT">
          <div className="admin-kv-list">
            <div><span>环境</span><strong>{health?.environment ?? "—"}</strong></div>
            <div><span>简历</span><strong>{fmtNumber(stats?.activity.total_resumes)}</strong></div>
            <div><span>匹配报告</span><strong>{fmtNumber(stats?.activity.total_matches)}</strong></div>
            <div><span>投递记录</span><strong>{fmtNumber(stats?.activity.total_applications)}</strong></div>
            <div><span>开放招聘会</span><strong>{fmtNumber(stats?.activity.open_fairs)}</strong></div>
            <div><span>近 7 天模型调用</span><strong>{fmtNumber(stats?.activity.llm_7d?.calls)}</strong></div>
          </div>
        </AdminCard>

        <AdminCard title="系统状态" eyebrow="SYSTEM STATUS">
          <div className="admin-status-row">
            <Pill tone={health?.status === "ok" ? "good" : "warn"}>
              API {health?.status ?? "unknown"}
            </Pill>
            <Pill tone={health?.llm?.configured === false ? "bad" : "neutral"}>
              LLM {health?.llm?.configured === false ? "未配置" : health?.llm?.provider ?? "unknown"}
            </Pill>
            <Pill tone="neutral">{health?.database?.journal_mode ?? "db unknown"}</Pill>
          </div>
          <div className="admin-kv-list admin-kv-list--compact">
            <div><span>Python</span><strong>{health?.python?.version?.split(" ")[0] ?? "—"}</strong></div>
            <div><span>数据表</span><strong>{health?.database?.table_counts ? Object.keys(health.database.table_counts).length : "—"}</strong></div>
            <div><span>PID</span><strong>{health?.process?.pid ?? "—"}</strong></div>
          </div>
        </AdminCard>
      </div>

      <div className="admin-two-col">
        <AdminCard title="最近注册用户" eyebrow="RECENT ACCOUNTS">
          {stats?.users?.recent?.length ? (
            <div className="admin-table-wrap">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>用户</th>
                    <th>邮箱</th>
                    <th>套餐</th>
                    <th>角色</th>
                    <th>注册</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.users.recent.slice(0, 8).map((user) => (
                    <tr key={user.id}>
                      <td>{user.name || "—"}</td>
                      <td>{user.email || "—"}</td>
                      <td>{user.tier}</td>
                      <td>{user.role === "admin" ? "管理员" : "用户"}</td>
                      <td>{user.created_at?.slice(0, 10) || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState>{loading ? "加载中…" : "暂无用户数据；P1 会接 /v1/admin/users 完整列表。"}</EmptyState>
          )}
        </AdminCard>

        <AdminCard title="独立控制台能力地图" eyebrow="P0 → P1">
          <div className="admin-quick-grid">
            {QUICK_LINKS.map((item) => (
              <Link key={item.to} to={item.to} className="admin-quick-link">
                <strong>{item.label}</strong>
                <small>{item.desc}</small>
              </Link>
            ))}
          </div>
        </AdminCard>
      </div>
    </div>
  );
}
