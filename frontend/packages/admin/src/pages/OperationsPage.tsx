import { useAdminSnapshot } from "../api/useAdminSnapshot";
import { AdminCard, EmptyState, fmtNumber, fmtPercent, Pill, StatTile } from "../components/AdminUi";

const FUNNEL_LABELS: Record<string, string> = {
  quiz_complete: "答题完成",
  share_code_created: "创建分享码",
  share_link_copied: "复制分享链接",
  profile_view_public: "公开档案浏览",
  hr_register_from_share: "HR 从分享注册",
  candidate_imported: "导入候选人",
  trial_started: "开始试用",
};

const CONVERSION_LABELS: Record<string, string> = {
  share_after_quiz: "答题 → 分享",
  view_after_share: "分享 → 浏览",
  import_after_view: "浏览 → 导入",
  trial_after_import: "导入 → 试用",
};

export function OperationsPage() {
  const { stats, funnel, narrative, loading, error, refresh } = useAdminSnapshot();

  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">OPERATIONS TRUTH</p>
          <h2>运营真相源</h2>
          <p>这里只放管理员真正要判断的数字：注册、漏斗、叙事闭环、产品事件。</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone="neutral">近 30 天</Pill>
          <button type="button" className="admin-button" onClick={() => void refresh()} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
        </div>
      </div>

      {error && <div className="admin-alert"><strong>数据加载失败</strong><span>{error}</span></div>}

      <div className="admin-stat-grid admin-stat-grid--four">
        <StatTile label="DAU 趋势样本" value={fmtNumber(stats?.activity.dau_trend?.length)} hint="days" tone="accent" />
        <StatTile label="近 30 天事件" value={fmtNumber(stats?.activity.events_30d?.length)} hint="event types" />
        <StatTile label="叙事会话" value={fmtNumber(narrative?.total_sessions)} hint="sessions" />
        <StatTile label="叙事完成率" value={fmtPercent(narrative?.completion_rate)} hint="completed" tone="good" />
      </div>

      <div className="admin-two-col">
        <AdminCard title="转化漏斗" eyebrow="FUNNEL / 30D">
          {funnel ? (
            <div className="admin-kv-list">
              {Object.entries(FUNNEL_LABELS).map(([key, label]) => (
                <div key={key}>
                  <span>{label}</span>
                  <strong>{fmtNumber(funnel.steps[key] ?? 0)}</strong>
                </div>
              ))}
              <div className="admin-divider" />
              {Object.entries(CONVERSION_LABELS).map(([key, label]) => (
                <div key={key}>
                  <span>{label}</span>
                  <strong>{fmtPercent((funnel.conversion[key] ?? 0) * 100)}</strong>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState>{loading ? "加载中…" : "暂无漏斗数据"}</EmptyState>
          )}
        </AdminCard>

        <AdminCard title="Phase 0 叙事闭环" eyebrow="PRODUCT NARRATIVE">
          {narrative ? (
            <div className="admin-kv-list">
              <div><span>完成会话</span><strong>{fmtNumber(narrative.completed_sessions)}</strong></div>
              <div><span>反馈数</span><strong>{fmtNumber(narrative.feedback_count)}</strong></div>
              <div><span>共鸣率</span><strong>{fmtPercent(narrative.resonance_rate)}</strong></div>
              <div><span>分享率</span><strong>{fmtPercent(narrative.share_rate)}</strong></div>
              <div><span>重玩意愿</span><strong>{fmtPercent(narrative.replay_intent_rate)}</strong></div>
            </div>
          ) : (
            <EmptyState>{loading ? "加载中…" : "暂无叙事数据"}</EmptyState>
          )}
        </AdminCard>
      </div>

      <AdminCard title="采集覆盖" eyebrow="DATA COVERAGE">
        {stats?.collection?.length ? (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead><tr><th>数据</th><th>条数</th><th>状态</th></tr></thead>
              <tbody>
                {stats.collection.map((row) => (
                  <tr key={row.key}>
                    <td>{row.label}</td>
                    <td>{fmtNumber(row.count)}</td>
                    <td><Pill tone={row.ready ? "good" : "warn"}>{row.ready ? "已采集" : "未采集"}</Pill></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState>{loading ? "加载中…" : "暂无采集覆盖记录"}</EmptyState>
        )}
      </AdminCard>
    </div>
  );
}
