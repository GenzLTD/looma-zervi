import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  ApiError,
  createAdminApi,
  type AdminUserDetail,
  type AdminUsersResponse,
} from "@looma/shared-core";
import { createAdminApiClient } from "../api/adminApiClient";
import { AdminCard, EmptyState, Pill, fmtNumber } from "../components/AdminUi";

const ROLES = ["user", "admin"];
const TIERS = ["free", "supporter", "pro", "enterprise"];
const PAGE_SIZE = 20;

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return String(error.body?.message || error.body?.error || error.message);
  }
  return error instanceof Error ? error.message : "操作失败";
}

export function UsersPage() {
  const api = useMemo(() => createAdminApi(createAdminApiClient()), []);
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [role, setRole] = useState("");
  const [tier, setTier] = useState("");
  const [status, setStatus] = useState<"active" | "deleted" | "all">("active");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<AdminUsersResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<AdminUserDetail | null>(null);
  const [draftRole, setDraftRole] = useState("user");
  const [draftTier, setDraftTier] = useState("free");
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.users({
        q: submittedQ || undefined,
        role: role || undefined,
        tier: tier || undefined,
        status,
        page,
        page_size: PAGE_SIZE,
      });
      setData(result);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [api, submittedQ, role, tier, status, page]);

  const loadDetail = useCallback(
    async (id: string) => {
      setActionError(null);
      try {
        const result = await api.user(id);
        setDetail(result);
        setDraftRole(result.role);
        setDraftTier(result.tier);
      } catch (err) {
        setActionError(errorMessage(err));
      }
    },
    [api],
  );

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    setPage(1);
    setSubmittedQ(q.trim());
  };

  const save = async () => {
    if (!selectedId) return;
    setSaving(true);
    setActionError(null);
    try {
      await api.updateUser(selectedId, { role: draftRole, tier: draftTier });
      await Promise.all([load(), loadDetail(selectedId)]);
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">USERS & PERMISSIONS</p>
          <h2>用户与权限</h2>
          <p>只开放角色与套餐变更；邮箱、密码、身份信息不在这个控制台改。</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone="accent">P1 LIVE</Pill>
          <button type="button" className="admin-button" onClick={() => void load()} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
        </div>
      </div>

      <AdminCard title="用户检索" eyebrow="SERVER-SIDE FILTERS">
        <form className="admin-filter-bar" onSubmit={submitSearch}>
          <input
            className="admin-input"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            placeholder="邮箱 / 姓名 / 用户 ID"
          />
          <select className="admin-input" value={role} onChange={(event) => setRole(event.target.value)}>
            <option value="">全部角色</option>
            {ROLES.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <select className="admin-input" value={tier} onChange={(event) => setTier(event.target.value)}>
            <option value="">全部套餐</option>
            {TIERS.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <select
            className="admin-input"
            value={status}
            onChange={(event) => setStatus(event.target.value as typeof status)}
          >
            <option value="active">正常</option>
            <option value="deleted">已注销</option>
            <option value="all">全部</option>
          </select>
          <button type="submit" className="admin-button">搜索</button>
        </form>
      </AdminCard>

      {error && <div className="admin-alert"><strong>用户列表加载失败</strong><span>{error}</span></div>}

      <AdminCard title={`用户列表（${fmtNumber(data?.total)}）`} eyebrow="USERS">
        {data?.users?.length ? (
          <>
            <div className="admin-table-wrap">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>用户</th>
                    <th>邮箱</th>
                    <th>角色</th>
                    <th>套餐</th>
                    <th>注册时间</th>
                    <th>状态</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.users.map((user) => (
                    <tr key={user.id}>
                      <td>{user.name || "—"}</td>
                      <td>{user.email || "—"}</td>
                      <td>
                        <Pill tone={user.role === "admin" ? "warn" : "neutral"}>{user.role}</Pill>
                      </td>
                      <td><Pill tone="accent">{user.tier}</Pill></td>
                      <td>{user.created_at?.slice(0, 10) || "—"}</td>
                      <td>{user.deleted_at ? "已注销" : "正常"}</td>
                      <td>
                        <button type="button" className="admin-link" onClick={() => setSelectedId(user.id)}>
                          详情
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="admin-pager">
              <button
                type="button"
                className="admin-button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                上一页
              </button>
              <span>第 {data.page} / {Math.max(1, Math.ceil(data.total / data.page_size))} 页</span>
              <button
                type="button"
                className="admin-button"
                disabled={!data.has_more}
                onClick={() => setPage((p) => p + 1)}
              >
                下一页
              </button>
            </div>
          </>
        ) : (
          <EmptyState>{loading ? "加载中…" : "没有匹配的用户"}</EmptyState>
        )}
      </AdminCard>

      {selectedId && detail && (
        <div className="admin-drawer-backdrop" onClick={() => setSelectedId(null)}>
          <aside className="admin-drawer" onClick={(event) => event.stopPropagation()}>
            <div className="admin-drawer__head">
              <div>
                <p className="admin-eyebrow">USER DETAIL</p>
                <h2>{detail.name || detail.email || "用户详情"}</h2>
                <p>{detail.email || detail.id}</p>
              </div>
              <button type="button" className="admin-button" onClick={() => setSelectedId(null)}>
                关闭
              </button>
            </div>

            {actionError && <div className="admin-alert"><span>{actionError}</span></div>}

            <div className="admin-drawer__section">
              <h3>权限与套餐</h3>
              <div className="admin-form-row">
                <label>
                  <span>角色</span>
                  <select className="admin-input" value={draftRole} onChange={(event) => setDraftRole(event.target.value)}>
                    {ROLES.map((item) => <option key={item} value={item}>{item}</option>)}
                  </select>
                </label>
                <label>
                  <span>套餐</span>
                  <select className="admin-input" value={draftTier} onChange={(event) => setDraftTier(event.target.value)}>
                    {TIERS.map((item) => <option key={item} value={item}>{item}</option>)}
                  </select>
                </label>
              </div>
              <button type="button" className="admin-button admin-button--primary" onClick={() => void save()} disabled={saving}>
                {saving ? "保存中…" : "保存变更（写入审计）"}
              </button>
            </div>

            <div className="admin-drawer__section">
              <h3>运营上下文</h3>
              <div className="admin-kv-list admin-kv-list--compact">
                <div><span>订单</span><strong>{fmtNumber(detail.counts.orders)}</strong></div>
                <div><span>授权记录</span><strong>{fmtNumber(detail.counts.consents)}</strong></div>
                <div><span>有效授权</span><strong>{fmtNumber(detail.counts.granted_consents)}</strong></div>
                <div><span>早期用户</span><strong>{detail.is_early_adopter ? "是" : "否"}</strong></div>
              </div>
            </div>

            <div className="admin-drawer__section">
              <h3>最近订单</h3>
              {detail.orders.length ? (
                <div className="admin-kv-list admin-kv-list--compact">
                  {detail.orders.slice(0, 5).map((order) => (
                    <div key={order.id}>
                      <span>{order.plan_id} · {order.status}</span>
                      <strong>{order.currency} {order.amount}</strong>
                    </div>
                  ))}
                </div>
              ) : <EmptyState>暂无订单</EmptyState>}
            </div>

            <div className="admin-drawer__section">
              <h3>最近授权</h3>
              {detail.consents.length ? (
                <div className="admin-kv-list admin-kv-list--compact">
                  {detail.consents.slice(0, 5).map((consent) => (
                    <div key={`${consent.scope}-${consent.created_at}`}>
                      <span>{consent.scope}</span>
                      <strong>{consent.status}</strong>
                    </div>
                  ))}
                </div>
              ) : <EmptyState>暂无授权记录</EmptyState>}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
