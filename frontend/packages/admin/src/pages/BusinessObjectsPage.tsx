import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  createAdminApi,
  type AdminApplication,
  type AdminCompany,
  type AdminFair,
  type AdminJob,
  type AdminApplicationsResponse,
  type AdminCompaniesResponse,
  type AdminFairsResponse,
  type AdminJobsResponse,
} from "@looma/shared-core";
import { createAdminApiClient } from "../api/adminApiClient";
import { AdminCard, EmptyState, Pill, fmtNumber } from "../components/AdminUi";

type Tab = "companies" | "jobs" | "fairs" | "applications";
type Detail = AdminCompany | AdminJob | AdminFair | AdminApplication | null;

const TABS: Array<{ key: Tab; label: string; desc: string }> = [
  { key: "companies", label: "企业", desc: "企业档案与招聘会展位" },
  { key: "jobs", label: "职位", desc: "职位发布与状态" },
  { key: "fairs", label: "招聘会", desc: "场次状态与参会企业" },
  { key: "applications", label: "投递记录", desc: "求职者投递与处理状态" },
];

const PAGE_SIZE = 20;

export function BusinessObjectsPage() {
  const api = useMemo(() => createAdminApi(createAdminApiClient()), []);
  const [tab, setTab] = useState<Tab>("companies");
  const [q, setQ] = useState("");
  const [submittedQ, setSubmittedQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [companies, setCompanies] = useState<AdminCompaniesResponse | null>(null);
  const [jobs, setJobs] = useState<AdminJobsResponse | null>(null);
  const [fairs, setFairs] = useState<AdminFairsResponse | null>(null);
  const [applications, setApplications] = useState<AdminApplicationsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const query = {
      q: submittedQ || undefined,
      status: status || undefined,
      page,
      page_size: PAGE_SIZE,
    };
    try {
      if (tab === "companies") setCompanies(await api.companies(query));
      if (tab === "jobs") setJobs(await api.jobs(query));
      if (tab === "fairs") setFairs(await api.fairs(query));
      if (tab === "applications") setApplications(await api.applications(query));
    } catch (err) {
      setError(err instanceof Error ? err.message : "业务对象加载失败");
    } finally {
      setLoading(false);
    }
  }, [api, tab, submittedQ, status, page]);

  const loadDetail = useCallback(async (id: string) => {
    try {
      if (tab === "companies") setDetail(await api.company(id));
      if (tab === "jobs") setDetail(await api.job(id));
      if (tab === "fairs") setDetail(await api.fair(id));
      if (tab === "applications") setDetail(await api.application(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "详情加载失败");
    }
  }, [api, tab]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setPage(1);
    setSubmittedQ("");
    setStatus("");
    setQ("");
    setDetail(null);
    setDetailId(null);
  }, [tab]);

  useEffect(() => {
    if (detailId) void loadDetail(detailId);
  }, [detailId, loadDetail]);

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    setPage(1);
    setSubmittedQ(q.trim());
  };

  const current =
    tab === "companies" ? companies
      : tab === "jobs" ? jobs
      : tab === "fairs" ? fairs
      : applications;

  const rows = current
    ? tab === "companies" ? (current as AdminCompaniesResponse).companies
      : tab === "jobs" ? (current as AdminJobsResponse).jobs
      : tab === "fairs" ? (current as AdminFairsResponse).fairs
      : (current as AdminApplicationsResponse).applications
    : [];

  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">BUSINESS OBJECTS</p>
          <h2>业务对象管理</h2>
          <p>企业、职位、招聘会、投递记录统一只读视图；这一阶段不提供写操作。</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone="accent">P1 READ-ONLY</Pill>
          <button type="button" className="admin-button" onClick={() => void load()} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
        </div>
      </div>

      <div className="admin-tab-bar">
        {TABS.map((item) => (
          <button
            key={item.key}
            type="button"
            className={`admin-tab${tab === item.key ? " admin-tab--active" : ""}`}
            onClick={() => setTab(item.key)}
          >
            <strong>{item.label}</strong>
            <small>{item.desc}</small>
          </button>
        ))}
      </div>

      {error && <div className="admin-alert"><strong>加载失败</strong><span>{error}</span></div>}

      <AdminCard title="筛选" eyebrow="SERVER-SIDE FILTERS">
        <form className="admin-filter-bar" onSubmit={submitSearch}>
          <input
            className="admin-input"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            placeholder="搜索关键词"
          />
          {tab !== "companies" && (
            <input
              className="admin-input"
              value={status}
              onChange={(event) => setStatus(event.target.value)}
              placeholder="状态，例如 published / open / submitted"
            />
          )}
          <button type="submit" className="admin-button">搜索</button>
        </form>
      </AdminCard>

      <AdminCard title={`${TABS.find((item) => item.key === tab)?.label}（${fmtNumber(current?.total)}）`} eyebrow="OBJECTS">
        {rows.length ? (
          <>
            <div className="admin-table-wrap">
              <table className="admin-table">
                <thead>
                  <tr>
                    {tab === "companies" && <><th>企业</th><th>行业</th><th>城市</th><th>展位</th><th>出席</th><th>职位数</th></>}
                    {tab === "jobs" && <><th>职位</th><th>企业</th><th>状态</th><th>Owner</th><th>创建时间</th></>}
                    {tab === "fairs" && <><th>招聘会</th><th>状态</th><th>开始</th><th>结束</th><th>参会企业</th></>}
                    {tab === "applications" && <><th>投递</th><th>求职者</th><th>职位</th><th>状态</th><th>创建时间</th></>}
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id}>
                      {tab === "companies" && <>
                        <td>{(row as AdminCompany).name}</td>
                        <td>{(row as AdminCompany).industry || "—"}</td>
                        <td>{(row as AdminCompany).city || "—"}</td>
                        <td>{(row as AdminCompany).booth_no || "—"}</td>
                        <td>{(row as AdminCompany).attendance || "—"}</td>
                        <td>{fmtNumber((row as AdminCompany).job_count)}</td>
                      </>}
                      {tab === "jobs" && <>
                        <td>{(row as AdminJob).title}</td>
                        <td>{(row as AdminJob).company || "—"}</td>
                        <td><Pill tone="accent">{(row as AdminJob).status}</Pill></td>
                        <td>{(row as AdminJob).user_id}</td>
                        <td>{(row as AdminJob).created_at?.slice(0, 10)}</td>
                      </>}
                      {tab === "fairs" && <>
                        <td>{(row as AdminFair).name}</td>
                        <td><Pill tone={(row as AdminFair).status === "open" ? "good" : "neutral"}>{(row as AdminFair).status}</Pill></td>
                        <td>{(row as AdminFair).starts_at || "—"}</td>
                        <td>{(row as AdminFair).ends_at || "—"}</td>
                        <td>{fmtNumber((row as AdminFair).company_count)}</td>
                      </>}
                      {tab === "applications" && <>
                        <td>{(row as AdminApplication).id}</td>
                        <td>{(row as AdminApplication).seeker_email || (row as AdminApplication).seeker_user_id}</td>
                        <td>{(row as AdminApplication).job_title || (row as AdminApplication).job_id}</td>
                        <td><Pill tone="warn">{(row as AdminApplication).status}</Pill></td>
                        <td>{(row as AdminApplication).created_at?.slice(0, 10)}</td>
                      </>}
                      <td>
                        <button type="button" className="admin-link" onClick={() => { setDetail(null); setDetailId(row.id); }}>
                          详情
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="admin-pager">
              <button type="button" className="admin-button" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>上一页</button>
              <span>第 {current?.page} / {Math.max(1, Math.ceil((current?.total ?? 0) / (current?.page_size ?? PAGE_SIZE)))} 页</span>
              <button type="button" className="admin-button" disabled={!current?.has_more} onClick={() => setPage((p) => p + 1)}>下一页</button>
            </div>
          </>
        ) : (
          <EmptyState>{loading ? "加载中…" : `暂无${TABS.find((item) => item.key === tab)?.label}数据`}</EmptyState>
        )}
      </AdminCard>

      {detailId && detail && (
        <div className="admin-drawer-backdrop" onClick={() => setDetailId(null)}>
          <aside className="admin-drawer" onClick={(event) => event.stopPropagation()}>
            <div className="admin-drawer__head">
              <div>
                <p className="admin-eyebrow">OBJECT DETAIL</p>
                <h2>{detailId}</h2>
              </div>
              <button type="button" className="admin-button" onClick={() => setDetailId(null)}>关闭</button>
            </div>
            <div className="admin-drawer__section">
              <pre className="admin-json">{JSON.stringify(detail, null, 2)}</pre>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
