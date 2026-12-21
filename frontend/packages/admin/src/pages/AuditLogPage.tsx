import { useCallback, useEffect, useMemo, useState } from "react";
import { createAdminApi, type AdminAuditLog } from "@looma/shared-core";
import { createAdminApiClient } from "../api/adminApiClient";
import { AdminCard, EmptyState, Pill } from "../components/AdminUi";

export function AuditLogPage() {
  const api = useMemo(() => createAdminApi(createAdminApiClient()), []);
  const [action, setAction] = useState("");
  const [logs, setLogs] = useState<AdminAuditLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.auditLog({
        action: action || undefined,
        limit: 100,
      });
      setLogs(result.logs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "审计日志加载失败");
    } finally {
      setLoading(false);
    }
  }, [api, action]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">AUDIT TRAIL</p>
          <h2>审计日志</h2>
          <p>管理端写操作统一留痕；这里能看到操作人、对象、前后值和时间。</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone="accent">P1 LIVE</Pill>
          <button type="button" className="admin-button" onClick={() => void load()} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
        </div>
      </div>

      <AdminCard title="筛选" eyebrow="FILTERS">
        <div className="admin-filter-bar">
          <input
            className="admin-input"
            value={action}
            onChange={(event) => setAction(event.target.value)}
            placeholder="action，例如 admin_user_update"
          />
          <button type="button" className="admin-button" onClick={() => void load()}>查询</button>
        </div>
      </AdminCard>

      {error && <div className="admin-alert"><strong>加载失败</strong><span>{error}</span></div>}

      <AdminCard title={`日志（${logs.length}）`} eyebrow="AUDIT LOGS">
        {logs.length ? (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>操作人</th>
                  <th>动作</th>
                  <th>对象</th>
                  <th>变更</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log) => (
                  <tr key={log.id}>
                    <td>{log.created_at?.slice(0, 19) || "—"}</td>
                    <td>{log.actor}</td>
                    <td><Pill tone="warn">{log.action}</Pill></td>
                    <td>{log.resource_type}:{log.resource_id}</td>
                    <td><code>{JSON.stringify(log.metadata || {})}</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState>{loading ? "加载中…" : "暂无审计记录。做一次用户角色/套餐变更后会在这里出现。"}</EmptyState>
        )}
      </AdminCard>
    </div>
  );
}
