/**
 * 投递管理 — 查看自己的投递，并可以撤回。
 * 投递本身要单独同意 application_submit。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, createJobsApi } from "@looma/shared-core";
import { createSaasApiClient } from "../../api/saasApiClient";

interface ApplicationRow {
  id: string;
  job_id: string;
  resume_id: string;
  status: string;
  created_at: string;
}

interface JobLabel {
  title: string;
  company: string;
}

export default function Applications() {
  const api = useMemo(() => createSaasApiClient(), []);
  const jobsApi = useMemo(() => createJobsApi(api), [api]);
  const [rows, setRows] = useState<ApplicationRow[]>([]);
  const [labels, setLabels] = useState<Record<string, JobLabel>>({});
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setMsg(null);
    try {
      const res = await api.get<{ applications: ApplicationRow[] }>("/v1/application");
      const applications = res.applications || [];
      setRows(applications);
      const next: Record<string, JobLabel> = {};
      await Promise.all(applications.map(async (item) => {
        try {
          const detail = await jobsApi.detail(item.job_id);
          next[item.job_id] = {
            title: detail.job?.title || item.job_id,
            company: detail.job?.company || "",
          };
        } catch {
          next[item.job_id] = { title: item.job_id, company: "" };
        }
      }));
      setLabels(next);
    } catch {
      setMsg("投递记录读取失败，请确认已登录。");
    } finally {
      setLoading(false);
    }
  }, [api, jobsApi]);

  useEffect(() => {
    void load();
  }, [load]);

  const withdraw = async (id: string) => {
    if (!window.confirm("确定撤回这次投递？撤回后对方不再看到这份简历。")) return;
    setBusyId(id);
    setMsg(null);
    try {
      await api.delete(`/v1/application/${id}`);
      await load();
    } catch (err) {
      if (err instanceof ApiError && err.body?.message) setMsg(String(err.body.message));
      else setMsg("撤回失败");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="max-w-3xl mx-auto">
      <h1 className="text-2xl font-bold mb-2" style={{ color: "var(--color-text-primary)" }}>
        投递管理
      </h1>
      <p className="text-sm mb-6" style={{ color: "var(--color-text-muted)" }}>
        投递要单独同意。可以在
        <Link to="/jobs" className="mx-1" style={{ color: "var(--color-primary)" }}>职位匹配</Link>
        里选择已保存的简历后投递，也可以在
        <Link to="/settings/consent" className="mx-1" style={{ color: "var(--color-primary)" }}>隐私授权</Link>
        里查看或撤回这项同意。
      </p>

      {msg && (
        <p className="text-sm mb-4" style={{ color: "var(--color-danger)" }}>{msg}</p>
      )}

      {loading ? (
        <p style={{ color: "var(--color-text-muted)" }}>加载中…</p>
      ) : rows.length === 0 ? (
        <p className="text-sm" style={{ color: "var(--color-text-muted)" }}>
          还没有投递。先保存一份简历，再到职位匹配页投递。
        </p>
      ) : (
        <ul className="space-y-3">
          {rows.map((item) => {
            const label = labels[item.job_id];
            const withdrawn = item.status === "withdrawn";
            return (
              <li
                key={item.id}
                className="rounded-lg p-4 flex items-start justify-between gap-4"
                style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
              >
                <div>
                  <p className="font-medium" style={{ color: "var(--color-text-primary)" }}>
                    {label?.title || item.job_id}
                  </p>
                  <p className="text-sm" style={{ color: "var(--color-text-secondary)" }}>
                    {label?.company}
                    {label?.company ? " · " : ""}
                    {withdrawn ? "已撤回" : "已投递"}
                    {item.created_at ? ` · ${item.created_at}` : ""}
                  </p>
                </div>
                {!withdrawn && (
                  <button
                    type="button"
                    disabled={busyId === item.id}
                    onClick={() => void withdraw(item.id)}
                    className="text-xs px-3 py-1.5 rounded border cursor-pointer bg-transparent disabled:opacity-50"
                    style={{ borderColor: "#e0e0e0", color: "var(--color-danger)" }}
                  >
                    {busyId === item.id ? "撤回中…" : "撤回"}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
