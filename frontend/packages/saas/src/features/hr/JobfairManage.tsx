/**
 * 招聘会管理 — 开办、登记参会企业、关闭或重新开放。
 * 不读取报名证件号。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, isAdmin } from "@looma/shared-core";
import { createSaasApiClient } from "../../api/saasApiClient";
import { useSaasAuthStore } from "../auth/authStore";

interface FairEvent {
  id: string;
  name: string;
  status: string;
  starts_at?: string | null;
  ends_at?: string | null;
  role?: string | null;
  company_count?: number;
  companies?: Array<{ id: string; name: string }>;
}

interface CompanyHit {
  id: string;
  name: string;
}

export default function JobfairManage() {
  const api = useMemo(() => createSaasApiClient(), []);
  const user = useSaasAuthStore((s) => s.user);
  const [events, setEvents] = useState<FairEvent[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<FairEvent | null>(null);
  const [name, setName] = useState("");
  const [startsAt, setStartsAt] = useState("");
  const [endsAt, setEndsAt] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<CompanyHit[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);

  const loadEvents = useCallback(async () => {
    try {
      const res = await api.get<{ events: FairEvent[] }>("/v1/jobfair/events");
      setEvents(res.events || []);
      setUnavailable(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setUnavailable(true);
        setMsg("招聘会接口没有打开。本机需要打开招聘会开关后，才能在这里开办或关闭场次。");
      } else {
        setMsg("招聘会列表读取失败");
      }
    }
  }, [api]);

  const loadDetail = useCallback(async (eventId: string) => {
    const res = await api.get<{ event: FairEvent }>(`/v1/jobfair/events/${eventId}`);
    setDetail(res.event);
  }, [api]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    void loadDetail(selectedId).catch(() => setMsg("这场招聘会读取失败"));
  }, [selectedId, loadDetail]);

  const createEvent = async () => {
    const trimmed = name.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const res = await api.post<{ event: FairEvent }>("/v1/jobfair/events", {
        name: trimmed,
        starts_at: startsAt || undefined,
        ends_at: endsAt || undefined,
      });
      setName("");
      await loadEvents();
      setSelectedId(res.event.id);
      setMsg("已开办。要进入这场匹配，还需要把自己登记为本场求职者，并登记参会企业。");
    } catch (err) {
      if (err instanceof ApiError && err.body?.message) setMsg(String(err.body.message));
      else setMsg("开办失败");
    } finally {
      setBusy(false);
    }
  };

  const setStatus = async (eventId: string, action: "close" | "open") => {
    setBusy(true);
    setMsg(null);
    try {
      await api.post(`/v1/jobfair/events/${eventId}/${action}`, {});
      await loadEvents();
      await loadDetail(eventId);
      setMsg(action === "close" ? "已关闭。求职窗口里不再出现这场。" : "已重新开放。");
    } catch (err) {
      if (err instanceof ApiError && err.body?.message) setMsg(String(err.body.message));
      else setMsg("状态更新失败");
    } finally {
      setBusy(false);
    }
  };

  const joinAsSeeker = async (eventId: string) => {
    if (!user?.id) return;
    if (!isAdmin(user.role) && !window.confirm("报名后，本场角色会改成求职者，你将不能再管理这场。继续？")) {
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      await api.post(`/v1/jobfair/events/${eventId}/members`, {
        user_id: user.id,
        role: "jobseeker",
      });
      await loadEvents();
      await loadDetail(eventId);
      setMsg("已登记为本场求职者。回到职位匹配页，刷新后可以选择这场。");
    } catch (err) {
      if (err instanceof ApiError && err.body?.message) setMsg(String(err.body.message));
      else setMsg("报名失败");
    } finally {
      setBusy(false);
    }
  };

  const searchCompanies = async () => {
    const q = query.trim();
    if (!q) {
      setHits([]);
      return;
    }
    try {
      const res = await api.get<{ companies: CompanyHit[] }>("/v1/companies", { q, page_size: 20 });
      setHits(res.companies || []);
    } catch {
      setMsg("企业搜索失败");
    }
  };

  const attachCompany = async (companyId: string) => {
    if (!selectedId) return;
    setBusy(true);
    setMsg(null);
    try {
      await api.post(`/v1/jobfair/events/${selectedId}/companies`, { company_id: companyId });
      await loadDetail(selectedId);
      await loadEvents();
      setMsg("已登记到本场。");
    } catch (err) {
      if (err instanceof ApiError && err.body?.message) setMsg(String(err.body.message));
      else setMsg("登记企业失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-3xl mx-auto">
      <h1 className="text-2xl font-bold mb-2" style={{ color: "var(--color-text-primary)" }}>
        招聘会
      </h1>
      <p className="text-sm mb-6" style={{ color: "var(--color-text-muted)" }}>
        在这里开办一场，登记参会企业，或关闭已经结束的场次。关闭后，求职者不能再选这场做匹配。
      </p>

      {msg && (
        <p className="text-sm mb-4" style={{ color: "var(--color-text-secondary)" }}>{msg}</p>
      )}

      {!unavailable && (
        <section
          className="rounded-lg p-4 mb-6"
          style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
        >
          <h2 className="text-sm font-semibold mb-3" style={{ color: "var(--color-text-primary)" }}>
            开办一场
          </h2>
          <div className="flex flex-col gap-2">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="招聘会名称"
              className="text-sm rounded border px-3 py-2"
              style={{ borderColor: "#e0e0e0" }}
            />
            <div className="flex gap-2 flex-wrap">
              <label className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                开始
                <input
                  type="date"
                  value={startsAt}
                  onChange={(e) => setStartsAt(e.target.value)}
                  className="ml-2 text-sm rounded border px-2 py-1"
                  style={{ borderColor: "#e0e0e0" }}
                />
              </label>
              <label className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                结束
                <input
                  type="date"
                  value={endsAt}
                  onChange={(e) => setEndsAt(e.target.value)}
                  className="ml-2 text-sm rounded border px-2 py-1"
                  style={{ borderColor: "#e0e0e0" }}
                />
              </label>
            </div>
            <button
              type="button"
              disabled={busy || !name.trim()}
              onClick={() => void createEvent()}
              className="self-start text-sm px-4 py-2 rounded text-white border-none cursor-pointer disabled:opacity-50"
              style={{ backgroundColor: "var(--color-primary)" }}
            >
              开办
            </button>
          </div>
        </section>
      )}

      <ul className="space-y-2 mb-6">
        {events.map((item) => (
          <li key={item.id}>
            <button
              type="button"
              onClick={() => setSelectedId(item.id)}
              className="w-full text-left rounded-lg p-3 cursor-pointer"
              style={{
                backgroundColor: "var(--color-bg-card)",
                border: selectedId === item.id ? "1px solid var(--color-primary)" : "1px solid #f0f0f0",
              }}
            >
              <span className="font-medium" style={{ color: "var(--color-text-primary)" }}>{item.name}</span>
              <span className="text-xs ml-2" style={{ color: "var(--color-text-muted)" }}>
                {item.status === "open" ? "开放" : "已关闭"}
                {` · ${item.company_count ?? 0} 家企业`}
                {item.starts_at || item.ends_at ? ` · ${item.starts_at || "不限"} 至 ${item.ends_at || "不限"}` : ""}
              </span>
            </button>
          </li>
        ))}
      </ul>

      {detail && (
        <section
          className="rounded-lg p-4"
          style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
        >
          <h2 className="text-base font-semibold mb-2" style={{ color: "var(--color-text-primary)" }}>
            {detail.name}
          </h2>
          <p className="text-sm mb-3" style={{ color: "var(--color-text-secondary)" }}>
            当前{detail.status === "open" ? "开放" : "已关闭"}
            {detail.role ? ` · 本场角色 ${detail.role}` : ""}
          </p>
          <div className="flex gap-2 flex-wrap mb-4">
            {detail.status === "open" ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => void setStatus(detail.id, "close")}
                className="text-xs px-3 py-1.5 rounded border cursor-pointer disabled:opacity-50"
                style={{ borderColor: "#e0e0e0", color: "var(--color-danger)" }}
              >
                关闭本场
              </button>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={() => void setStatus(detail.id, "open")}
                className="text-xs px-3 py-1.5 rounded border cursor-pointer disabled:opacity-50"
                style={{ borderColor: "var(--color-primary)", color: "var(--color-primary)" }}
              >
                重新开放
              </button>
            )}
            {detail.role !== "jobseeker" && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void joinAsSeeker(detail.id)}
                className="text-xs px-3 py-1.5 rounded border-none text-white cursor-pointer disabled:opacity-50"
                style={{ backgroundColor: "var(--color-primary)" }}
              >
                登记为本场求职者
              </button>
            )}
          </div>

          <p className="text-xs mb-2" style={{ color: "var(--color-text-muted)" }}>已登记企业</p>
          {(detail.companies || []).length === 0 ? (
            <p className="text-sm mb-3" style={{ color: "var(--color-text-muted)" }}>还没有参会企业。没有企业时，这场匹配不到岗位。</p>
          ) : (
            <ul className="text-sm mb-3 space-y-1">
              {(detail.companies || []).map((company) => (
                <li key={company.id} style={{ color: "var(--color-text-secondary)" }}>{company.name}</li>
              ))}
            </ul>
          )}

          <div className="flex gap-2 mb-2">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="按企业名称搜索"
              className="flex-1 text-sm rounded border px-3 py-2"
              style={{ borderColor: "#e0e0e0" }}
            />
            <button
              type="button"
              onClick={() => void searchCompanies()}
              className="text-sm px-3 py-2 rounded border cursor-pointer"
              style={{ borderColor: "var(--color-primary)", color: "var(--color-primary)" }}
            >
              搜索
            </button>
          </div>
          <ul className="space-y-1">
            {hits.map((company) => (
              <li key={company.id} className="flex items-center justify-between gap-2 text-sm">
                <span style={{ color: "var(--color-text-secondary)" }}>{company.name}</span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void attachCompany(company.id)}
                  className="text-xs px-2 py-1 rounded border cursor-pointer disabled:opacity-50"
                  style={{ borderColor: "var(--color-primary)", color: "var(--color-primary)" }}
                >
                  登记
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
