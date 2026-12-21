import { useAdminSnapshot } from "../api/useAdminSnapshot";
import { AdminCard, EmptyState, fmtNumber, Pill, StatTile } from "../components/AdminUi";

export function SystemPage() {
  const { stats, health, loading, error, refresh } = useAdminSnapshot();

  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">SYSTEM OPERATIONS</p>
          <h2>系统运维</h2>
          <p>管理员需要看到服务是否活着、模型是否可用、数据库是否在增长。</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone={health?.status === "ok" ? "good" : "warn"}>{health?.status ?? "unknown"}</Pill>
          <button type="button" className="admin-button" onClick={() => void refresh()} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
        </div>
      </div>

      {error && <div className="admin-alert"><strong>健康检查失败</strong><span>{error}</span></div>}

      <div className="admin-stat-grid admin-stat-grid--four">
        <StatTile label="API 状态" value={health?.status ?? "—"} hint="health" tone={health?.status === "ok" ? "good" : "warn"} />
        <StatTile label="数据库" value={health?.database?.size_mb != null ? `${health.database.size_mb} MB` : "—"} hint="sqlite" />
        <StatTile label="近 7 天调用" value={fmtNumber(stats?.activity.llm_7d?.calls)} hint="llm calls" tone="accent" />
        <StatTile label="调用失败" value={fmtNumber(stats?.activity.llm_7d?.errors)} hint="errors" tone="warn" />
      </div>

      <div className="admin-two-col">
        <AdminCard title="运行时" eyebrow="RUNTIME">
          {health ? (
            <div className="admin-kv-list">
              <div><span>服务</span><strong>{health.service}</strong></div>
              <div><span>环境</span><strong>{health.environment}</strong></div>
              <div><span>平台</span><strong>{health.platform}</strong></div>
              <div><span>Python</span><strong>{health.python.version}</strong></div>
              <div><span>PID</span><strong>{health.process.pid}</strong></div>
              <div><span>启动时间</span><strong>{health.process.start_time ?? "—"}</strong></div>
            </div>
          ) : (
            <EmptyState>{loading ? "加载中…" : "暂无健康数据"}</EmptyState>
          )}
        </AdminCard>

        <AdminCard title="模型与数据库" eyebrow="DEPENDENCIES">
          {health ? (
            <div className="admin-kv-list">
              <div><span>LLM Provider</span><strong>{health.llm.provider}</strong></div>
              <div><span>配置状态</span><strong>{health.llm.configured === false ? "未配置" : "已配置"}</strong></div>
              <div><span>Embedding</span><strong>{health.llm.embedding_model}</strong></div>
              <div><span>Provider 顺序</span><strong>{health.llm.provider_order?.join(" → ") || "—"}</strong></div>
              <div><span>Journal Mode</span><strong>{health.database.journal_mode}</strong></div>
              <div><span>数据表</span><strong>{Object.keys(health.database.table_counts).length}</strong></div>
            </div>
          ) : (
            <EmptyState>{loading ? "加载中…" : "暂无依赖数据"}</EmptyState>
          )}
        </AdminCard>
      </div>

      <AdminCard title="近 7 天模型调用" eyebrow="LLM USAGE">
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead><tr><th>Provider</th><th>调用</th><th>失败</th></tr></thead>
            <tbody>
              {(stats?.activity.llm_by_provider ?? []).map((row) => (
                <tr key={row.provider}>
                  <td>{row.provider}</td>
                  <td>{fmtNumber(row.calls)}</td>
                  <td>{fmtNumber(row.errors)}</td>
                </tr>
              ))}
              {!stats?.activity.llm_by_provider?.length && (
                <tr><td colSpan={3}>{loading ? "加载中…" : "暂无模型调用记录"}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </AdminCard>
    </div>
  );
}
