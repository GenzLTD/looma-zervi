import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  createAdminApi,
  type AdminSupportSummary,
  type AdminSupportTicketsResponse,
  type AdminUserListItem,
  type SupportTicket,
  type SupportTicketDetail,
} from "@looma/shared-core";
import { createAdminApiClient } from "../api/adminApiClient";
import { AdminCard, EmptyState, Pill, StatTile, fmtNumber } from "../components/AdminUi";

const STATUSES = ["open", "pending", "resolved", "closed"];
const PRIORITIES = ["low", "normal", "high", "urgent"];
const CATEGORIES = ["general", "account", "billing", "job", "technical", "feedback", "other"];

const STATUS_LABEL: Record<string, string> = {
  open: "待处理",
  pending: "等待用户",
  resolved: "已解决",
  closed: "已关闭",
};
const PRIORITY_LABEL: Record<string, string> = {
  low: "低",
  normal: "普通",
  high: "高",
  urgent: "紧急",
};
const CATEGORY_LABEL: Record<string, string> = {
  general: "通用",
  account: "账号",
  billing: "支付",
  job: "求职",
  technical: "技术",
  feedback: "反馈",
  other: "其他",
};

const PAGE_SIZE = 20;

function statusTone(status: string): "good" | "warn" | "bad" | "neutral" {
  if (status === "open") return "bad";
  if (status === "pending") return "warn";
  if (status === "resolved") return "good";
  return "neutral";
}

function priorityTone(priority: string): "good" | "warn" | "bad" | "neutral" {
  if (priority === "urgent") return "bad";
  if (priority === "high") return "warn";
  if (priority === "normal") return "neutral";
  return "good";
}

/** SQLite datetime('now') stores UTC; append Z so JS does not treat it as local time. */
function slaState(ticket: SupportTicket): { label: string; tone: "good" | "warn" | "bad" | "neutral" } {
  if (!ticket.sla_due_at) return { label: "—", tone: "neutral" };
  if (ticket.resolved_at || ticket.closed_at) return { label: "已闭环", tone: "good" };
  const due = new Date(`${ticket.sla_due_at.replace(" ", "T")}Z`).getTime();
  if (Number.isNaN(due)) return { label: "—", tone: "neutral" };
  const diff = due - Date.now();
  if (diff < 0) return { label: "已超时", tone: "bad" };
  const hours = diff / 3_600_000;
  if (hours < 4) return { label: `剩余 ${hours.toFixed(1)}h`, tone: "warn" };
  return { label: `剩余 ${Math.round(hours)}h`, tone: "neutral" };
}

export function SupportTicketsPage() {
  const api = useMemo(() => createAdminApi(createAdminApiClient()), []);
  const [summary, setSummary] = useState<AdminSupportSummary | null>(null);
  const [data, setData] = useState<AdminSupportTicketsResponse | null>(null);
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [category, setCategory] = useState("");
  const [assignee, setAssignee] = useState("");
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [detailId, setDetailId] = useState<string | null>(null);
  const [detail, setDetail] = useState<SupportTicketDetail | null>(null);
  const [replyBody, setReplyBody] = useState("");
  const [isInternal, setIsInternal] = useState(false);
  const [busy, setBusy] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({
    subject: "",
    body: "",
    user_id: "",
    category: "general",
    priority: "normal",
    assignee_id: "",
  });
  const [assignees, setAssignees] = useState<AdminUserListItem[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextData, nextSummary] = await Promise.all([
        api.tickets({
          q: submittedQ || undefined,
          status: status || undefined,
          priority: priority || undefined,
          category: category || undefined,
          assignee: assignee || undefined,
          page,
          page_size: PAGE_SIZE,
        }),
        api.supportSummary(),
      ]);
      setData(nextData);
      setSummary(nextSummary);
    } catch (err) {
      setError(err instanceof Error ? err.message : "工单队列加载失败");
    } finally {
      setLoading(false);
    }
  }, [api, submittedQ, status, priority, category, assignee, page]);

  const loadDetail = useCallback(async (id: string) => {
    setDetail(null);
    try {
      setDetail(await api.ticket(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "工单详情加载失败");
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (detailId) void loadDetail(detailId);
  }, [detailId, loadDetail]);

  useEffect(() => {
    if (!createOpen) return;
    void api.users({ page: 1, page_size: 100 }).then((res) => {
      setAssignees(res.users ?? []);
    }).catch(() => setAssignees([]));
  }, [api, createOpen]);

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    setPage(1);
    setSubmittedQ(q.trim());
  };

  const refreshAfterWrite = useCallback(async (ticket: SupportTicketDetail) => {
    setDetail(ticket);
    await load();
  }, [load]);

  const changeField = async (key: "status" | "priority" | "category" | "assignee_id", value: string) => {
    if (!detailId) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.updateTicket(detailId, { [key]: value || null });
      await refreshAfterWrite(result.ticket);
    } catch (err) {
      setError(err instanceof Error ? err.message : "工单更新失败");
    } finally {
      setBusy(false);
    }
  };

  const sendReply = async (event: FormEvent) => {
    event.preventDefault();
    if (!detailId || !replyBody.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.replyTicket(detailId, {
        body: replyBody.trim(),
        is_internal: isInternal,
      });
      setReplyBody("");
      setIsInternal(false);
      await refreshAfterWrite(result.ticket);
    } catch (err) {
      setError(err instanceof Error ? err.message : "回复失败");
    } finally {
      setBusy(false);
    }
  };

  const createTicket = async (event: FormEvent) => {
    event.preventDefault();
    if (!form.subject.trim() || !form.body.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.createTicket({
        subject: form.subject.trim(),
        body: form.body.trim(),
        user_id: form.user_id.trim() || null,
        category: form.category,
        priority: form.priority,
        assignee_id: form.assignee_id || null,
      });
      setCreateOpen(false);
      setForm({ subject: "", body: "", user_id: "", category: "general", priority: "normal", assignee_id: "" });
      setDetailId(result.ticket.id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建工单失败");
    } finally {
      setBusy(false);
    }
  };

  const rows = data?.tickets ?? [];
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / (data?.page_size ?? PAGE_SIZE)));

  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">SUPPORT DESK</p>
          <h2>客服工单台</h2>
          <p>独立工单队列、回复轨迹与 SLA 状态；所有写入操作留痕到审计日志。</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone="accent">P1 WRITE</Pill>
          <button type="button" className="admin-button" onClick={() => void load()} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
          <button type="button" className="admin-button admin-button--primary" onClick={() => setCreateOpen(true)}>
            新建工单
          </button>
        </div>
      </div>

      <div className="admin-stat-grid admin-stat-grid--four">
        <StatTile label="待处理" value={fmtNumber(summary?.by_status?.open)} tone="bad" hint="open" />
        <StatTile label="等待用户" value={fmtNumber(summary?.by_status?.pending)} tone="warn" hint="pending" />
        <StatTile label="未分配" value={fmtNumber(summary?.unassigned)} tone="accent" hint="open / pending" />
        <StatTile label="SLA 已超时" value={fmtNumber(summary?.sla_breached)} tone="bad" hint="open / pending" />
      </div>

      {error && <div className="admin-alert"><strong>操作失败</strong><span>{error}</span></div>}

      <AdminCard title="筛选" eyebrow="SERVER-SIDE FILTERS">
        <form className="admin-filter-bar" onSubmit={submitSearch}>
          <input
            className="admin-input"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            placeholder="工单号 / 标题 / 用户邮箱"
          />
          <select className="admin-input" value={status} onChange={(event) => { setStatus(event.target.value); setPage(1); }}>
            <option value="">全部状态</option>
            {STATUSES.map((value) => <option key={value} value={value}>{STATUS_LABEL[value]}</option>)}
          </select>
          <select className="admin-input" value={priority} onChange={(event) => { setPriority(event.target.value); setPage(1); }}>
            <option value="">全部优先级</option>
            {PRIORITIES.map((value) => <option key={value} value={value}>{PRIORITY_LABEL[value]}</option>)}
          </select>
          <select className="admin-input" value={category} onChange={(event) => { setCategory(event.target.value); setPage(1); }}>
            <option value="">全部分类</option>
            {CATEGORIES.map((value) => <option key={value} value={value}>{CATEGORY_LABEL[value]}</option>)}
          </select>
          <select className="admin-input" value={assignee} onChange={(event) => { setAssignee(event.target.value); setPage(1); }}>
            <option value="">全部处理人</option>
            <option value="unassigned">未分配</option>
            {assignees.map((user) => (
              <option key={user.id} value={user.id}>{user.email || user.name || user.id}</option>
            ))}
          </select>
          <button type="submit" className="admin-button">搜索</button>
        </form>
      </AdminCard>

      <AdminCard title={`工单队列（${fmtNumber(data?.total)}）`} eyebrow="TICKETS">
        {rows.length ? (
          <>
            <div className="admin-table-wrap">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>工单号</th><th>标题</th><th>用户</th><th>分类</th>
                    <th>优先级</th><th>状态</th><th>处理人</th><th>SLA</th><th>创建时间</th><th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((ticket) => {
                    const sla = slaState(ticket);
                    return (
                      <tr key={ticket.id}>
                        <td>{ticket.ticket_no}</td>
                        <td>{ticket.subject}</td>
                        <td>{ticket.user_email || ticket.user_name || "—"}</td>
                        <td>{CATEGORY_LABEL[ticket.category] || ticket.category}</td>
                        <td><Pill tone={priorityTone(ticket.priority)}>{PRIORITY_LABEL[ticket.priority] || ticket.priority}</Pill></td>
                        <td><Pill tone={statusTone(ticket.status)}>{STATUS_LABEL[ticket.status] || ticket.status}</Pill></td>
                        <td>{ticket.assignee_name || ticket.assignee_id || "未分配"}</td>
                        <td><Pill tone={sla.tone}>{sla.label}</Pill></td>
                        <td>{ticket.created_at?.slice(0, 16).replace("T", " ")}</td>
                        <td>
                          <button type="button" className="admin-link" onClick={() => { setDetail(null); setReplyBody(""); setDetailId(ticket.id); }}>
                            处理
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="admin-pager">
              <button type="button" className="admin-button" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>上一页</button>
              <span>第 {data?.page} / {totalPages} 页</span>
              <button type="button" className="admin-button" disabled={!data?.has_more} onClick={() => setPage((p) => p + 1)}>下一页</button>
            </div>
          </>
        ) : (
          <EmptyState>{loading ? "加载中…" : "暂无符合条件的工单"}</EmptyState>
        )}
      </AdminCard>

      {detailId && detail && (
        <div className="admin-drawer-backdrop" onClick={() => setDetailId(null)}>
          <aside className="admin-drawer" onClick={(event) => event.stopPropagation()}>
            <div className="admin-drawer__head">
              <div>
                <p className="admin-eyebrow">TICKET · {detail.ticket_no}</p>
                <h2>{detail.subject}</h2>
                <p>{STATUS_LABEL[detail.status] || detail.status} · 创建于 {detail.created_at}</p>
              </div>
              <button type="button" className="admin-button" onClick={() => setDetailId(null)}>关闭</button>
            </div>

            <div className="admin-drawer__section">
              <h3>工单处理</h3>
              <div className="admin-form-row">
                <label>
                  <span>状态</span>
                  <select className="admin-input" value={detail.status} disabled={busy}
                    onChange={(event) => void changeField("status", event.target.value)}>
                    {STATUSES.map((value) => <option key={value} value={value}>{STATUS_LABEL[value]}</option>)}
                  </select>
                </label>
                <label>
                  <span>优先级</span>
                  <select className="admin-input" value={detail.priority} disabled={busy}
                    onChange={(event) => void changeField("priority", event.target.value)}>
                    {PRIORITIES.map((value) => <option key={value} value={value}>{PRIORITY_LABEL[value]}</option>)}
                  </select>
                </label>
                <label>
                  <span>分类</span>
                  <select className="admin-input" value={detail.category} disabled={busy}
                    onChange={(event) => void changeField("category", event.target.value)}>
                    {CATEGORIES.map((value) => <option key={value} value={value}>{CATEGORY_LABEL[value]}</option>)}
                  </select>
                </label>
                <label>
                  <span>处理人 ID（留空=未分配）</span>
                  <input className="admin-input" defaultValue={detail.assignee_id ?? ""} key={`assignee-${detail.assignee_id}`}
                    onBlur={(event) => {
                      const next = event.target.value.trim();
                      if (next !== (detail.assignee_id ?? "")) void changeField("assignee_id", next);
                    }}
                    placeholder="user id" />
                </label>
              </div>
              <p className="admin-hint-text">
                SLA 截止 {detail.sla_due_at || "—"} · 首次响应 {detail.first_response_at || "尚未响应"}
                {detail.resolved_at ? ` · 解决于 ${detail.resolved_at}` : ""}
                {detail.closed_at ? ` · 关闭于 ${detail.closed_at}` : ""}
              </p>
            </div>

            <div className="admin-drawer__section">
              <h3>回复轨迹（{detail.messages.length}）</h3>
              <div className="admin-thread">
                {detail.messages.length ? detail.messages.map((message) => (
                  <div key={message.id} className={`admin-message${message.is_internal ? " admin-message--internal" : ""}`}>
                    <div className="admin-message__meta">
                      <strong>{message.author_name || message.author_email || message.author_id}</strong>
                      <span>{message.is_internal ? "内部备注" : "公开回复"}</span>
                      <span>{message.created_at}</span>
                    </div>
                    <p>{message.body}</p>
                  </div>
                )) : <EmptyState>暂无回复</EmptyState>}
              </div>
              <form className="admin-reply" onSubmit={sendReply}>
                <textarea
                  className="admin-input admin-textarea"
                  value={replyBody}
                  onChange={(event) => setReplyBody(event.target.value)}
                  placeholder={isInternal ? "内部备注，不触发 SLA 首次响应…" : "输入公开回复…"}
                  rows={4}
                />
                <div className="admin-reply__actions">
                  <label className="admin-check">
                    <input type="checkbox" checked={isInternal} onChange={(event) => setIsInternal(event.target.checked)} />
                    内部备注
                  </label>
                  <button type="submit" className="admin-button admin-button--primary" disabled={busy || !replyBody.trim()}>
                    发送回复
                  </button>
                </div>
              </form>
            </div>
          </aside>
        </div>
      )}

      {createOpen && (
        <div className="admin-drawer-backdrop" onClick={() => setCreateOpen(false)}>
          <aside className="admin-drawer" onClick={(event) => event.stopPropagation()}>
            <div className="admin-drawer__head">
              <div>
                <p className="admin-eyebrow">NEW TICKET</p>
                <h2>新建工单</h2>
              </div>
              <button type="button" className="admin-button" onClick={() => setCreateOpen(false)}>取消</button>
            </div>
            <form onSubmit={createTicket}>
              <div className="admin-drawer__section">
                <div className="admin-form-row">
                  <label>
                    <span>标题 *</span>
                    <input className="admin-input" value={form.subject}
                      onChange={(event) => setForm({ ...form, subject: event.target.value })} required />
                  </label>
                  <label>
                    <span>关联用户 ID（可选）</span>
                    <input className="admin-input" value={form.user_id}
                      onChange={(event) => setForm({ ...form, user_id: event.target.value })} placeholder="user id" />
                  </label>
                  <label>
                    <span>分类</span>
                    <select className="admin-input" value={form.category}
                      onChange={(event) => setForm({ ...form, category: event.target.value })}>
                      {CATEGORIES.map((value) => <option key={value} value={value}>{CATEGORY_LABEL[value]}</option>)}
                    </select>
                  </label>
                  <label>
                    <span>优先级（决定 SLA）</span>
                    <select className="admin-input" value={form.priority}
                      onChange={(event) => setForm({ ...form, priority: event.target.value })}>
                      {PRIORITIES.map((value) => <option key={value} value={value}>{PRIORITY_LABEL[value]}</option>)}
                    </select>
                  </label>
                  <label>
                    <span>指定处理人（可选）</span>
                    <select className="admin-input" value={form.assignee_id}
                      onChange={(event) => setForm({ ...form, assignee_id: event.target.value })}>
                      <option value="">未分配</option>
                      {assignees.map((user) => (
                        <option key={user.id} value={user.id}>{user.email || user.name || user.id}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <label>
                  <span>初始描述 *</span>
                  <textarea className="admin-input admin-textarea" rows={5} value={form.body}
                    onChange={(event) => setForm({ ...form, body: event.target.value })} required />
                </label>
              </div>
              <div className="admin-drawer__section">
                <button type="submit" className="admin-button admin-button--primary" disabled={busy || !form.subject.trim() || !form.body.trim()}>
                  创建工单
                </button>
              </div>
            </form>
          </aside>
        </div>
      )}
    </div>
  );
}
