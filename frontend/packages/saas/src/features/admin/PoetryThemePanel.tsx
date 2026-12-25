/**
 * PoetryThemePanel — 诗词主题修复 + 「补主题」活动征集管理
 *
 * 挂载在管理看板（/admin）内，仅 admin 可见：
 *   - 主题覆盖率与分布（源数据 theme 缺失的修复进度）
 *   - 待补诗词列表：搜索 / 分页 / 直接标注主题（受控词表）
 *   - 用户征集审核：通过（写入 poems.theme）/ 驳回
 *   - 活动配置：开关、标题、说明、截止时间
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  createAdminApi,
  type AdminPoetryPoem,
  type AdminPoetryPoemsResponse,
  type AdminPoetrySuggestion,
  type AdminPoetrySuggestionsResponse,
  type PoetryThemeCampaign,
  type PoetryThemeSummaryResponse,
} from "@looma/shared-core";
import { createSaasApiClient } from "../../api/saasApiClient";

const PAGE_SIZE = 10;

function formatNumber(n: number | undefined | null): string {
  if (n == null) return "—";
  return n.toLocaleString("zh-CN");
}

function errMsg(e: unknown, fallback: string): string {
  const err = e as { message?: string; body?: { message?: string } };
  return err?.body?.message || err?.message || fallback;
}

function toLocalInput(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours(),
  )}:${pad(d.getMinutes())}`;
}

function fromLocalInput(v: string): string {
  if (!v) return "";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString();
}

const STATUS_LABELS: Record<string, string> = {
  pending: "待审核",
  approved: "已通过",
  rejected: "已驳回",
};

function Metric({ label, value, color }: { label: string; value: string | number; color?: string }) {
  return (
    <div className="text-center">
      <div className="text-xl font-bold" style={{ color: color ?? "var(--color-primary)" }}>
        {value}
      </div>
      <div className="text-xs mt-1" style={{ color: "var(--color-text-muted)" }}>
        {label}
      </div>
    </div>
  );
}

function Panel({ title, children, className = "" }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <div
      className={`rounded-lg p-5 ${className}`}
      style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
    >
      <h3 className="text-sm font-medium mb-3" style={{ color: "var(--color-text-secondary)" }}>
        {title}
      </h3>
      {children}
    </div>
  );
}

const inputStyle: React.CSSProperties = {
  borderColor: "var(--color-border)",
  color: "var(--color-text-primary)",
  backgroundColor: "transparent",
};

export default function PoetryThemePanel() {
  const api = useMemo(() => createAdminApi(createSaasApiClient()), []);

  const [summary, setSummary] = useState<PoetryThemeSummaryResponse | null>(null);
  const [poems, setPoems] = useState<AdminPoetryPoemsResponse | null>(null);
  const [suggestions, setSuggestions] = useState<AdminPoetrySuggestionsResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const [tab, setTab] = useState<"poems" | "suggestions">("poems");

  // 待补诗词：搜索与分页
  const [queryInput, setQueryInput] = useState("");
  const [query, setQuery] = useState("");
  const [poemPage, setPoemPage] = useState(1);
  const [draftThemes, setDraftThemes] = useState<Record<number, string>>({});

  // 征集审核：状态筛选与分页
  const [suggestionStatus, setSuggestionStatus] = useState<"pending" | "approved" | "rejected" | "all">("pending");
  const [suggestionPage, setSuggestionPage] = useState(1);

  // 活动配置表单
  const [campaignEnabled, setCampaignEnabled] = useState(false);
  const [campaignTitle, setCampaignTitle] = useState("");
  const [campaignSubtitle, setCampaignSubtitle] = useState("");
  const [campaignEndsAt, setCampaignEndsAt] = useState("");

  const applyCampaign = useCallback((c: PoetryThemeCampaign) => {
    setCampaignEnabled(c.enabled);
    setCampaignTitle(c.title || "");
    setCampaignSubtitle(c.subtitle || "");
    setCampaignEndsAt(toLocalInput(c.ends_at || ""));
  }, []);

  const loadSummary = useCallback(async () => {
    const s = await api.poetryThemeSummary();
    setSummary(s);
    return s;
  }, [api]);

  const loadPoems = useCallback(
    async (page: number, q: string) => {
      const res = await api.poetryPoems({
        missing_theme: 1,
        q: q || undefined,
        page,
        page_size: PAGE_SIZE,
      });
      setPoems(res);
      return res;
    },
    [api],
  );

  const loadSuggestions = useCallback(
    async (status: typeof suggestionStatus, page: number) => {
      const res = await api.poetrySuggestions({ status, page, page_size: PAGE_SIZE });
      setSuggestions(res);
      return res;
    },
    [api],
  );

  const refreshAll = useCallback(
    async (opts?: { poemPage?: number; query?: string; suggestionPage?: number; suggestionStatus?: typeof suggestionStatus }) => {
      const pPage = opts?.poemPage ?? poemPage;
      const q = opts?.query ?? query;
      const sPage = opts?.suggestionPage ?? suggestionPage;
      const sStatus = opts?.suggestionStatus ?? suggestionStatus;
      const [s] = await Promise.all([
        loadSummary(),
        loadPoems(pPage, q),
        loadSuggestions(sStatus, sPage),
      ]);
      applyCampaign(s.campaign);
    },
    [loadSummary, loadPoems, loadSuggestions, applyCampaign, poemPage, query, suggestionPage, suggestionStatus],
  );

  useEffect(() => {
    let alive = true;
    (async () => {
      setLoading(true);
      setError(null);
      try {
        const [s] = await Promise.all([
          loadSummary(),
          loadPoems(1, ""),
          loadSuggestions("pending", 1),
        ]);
        if (alive) applyCampaign(s.campaign);
      } catch (e) {
        if (alive) setError(errMsg(e, "加载诗词主题数据失败"));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
    // 仅首次挂载加载
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const flash = (msg: string) => {
    setNotice(msg);
    setError(null);
  };

  // ── 待补诗词：标注主题 ──
  const handleAssignTheme = async (poem: AdminPoetryPoem) => {
    const theme = draftThemes[poem.id];
    if (!theme) {
      setError("请先为这首诗选择主题");
      return;
    }
    setBusyKey(`poem-${poem.id}`);
    setError(null);
    try {
      await api.updatePoetryPoem(poem.id, theme);
      flash(`已为《${poem.title}》标注主题「${theme}」`);
      setDraftThemes((prev) => {
        const next = { ...prev };
        delete next[poem.id];
        return next;
      });
      // 当前页删掉最后一条时回退一页
      const remaining = (poems?.items.length ?? 1) - 1;
      const nextPage = remaining === 0 && poemPage > 1 ? poemPage - 1 : poemPage;
      if (nextPage !== poemPage) setPoemPage(nextPage);
      await refreshAll({ poemPage: nextPage });
    } catch (e) {
      setError(errMsg(e, "标注主题失败"));
    } finally {
      setBusyKey(null);
    }
  };

  // ── 征集审核：通过 / 驳回 ──
  const handleReview = async (item: AdminPoetrySuggestion, action: "approve" | "reject") => {
    setBusyKey(`sug-${item.id}`);
    setError(null);
    try {
      if (action === "approve") {
        await api.approvePoetrySuggestion(item.id);
        flash(`已通过《${item.poem_title}》的主题「${item.theme}」，并写入诗库`);
      } else {
        await api.rejectPoetrySuggestion(item.id);
        flash(`已驳回《${item.poem_title}》的主题建议「${item.theme}」`);
      }
      const remaining = (suggestions?.items.length ?? 1) - 1;
      const nextPage = remaining === 0 && suggestionPage > 1 ? suggestionPage - 1 : suggestionPage;
      if (nextPage !== suggestionPage) setSuggestionPage(nextPage);
      await refreshAll({ suggestionPage: nextPage });
    } catch (e) {
      setError(errMsg(e, "审核失败"));
    } finally {
      setBusyKey(null);
    }
  };

  // ── 活动配置保存 ──
  const handleSaveCampaign = async () => {
    setBusyKey("campaign");
    setError(null);
    try {
      const saved = await api.updatePoetryCampaign({
        enabled: campaignEnabled,
        title: campaignTitle.trim(),
        subtitle: campaignSubtitle.trim(),
        ends_at: fromLocalInput(campaignEndsAt),
      });
      applyCampaign(saved);
      await loadSummary();
      flash(
        saved.active
          ? "活动已保存并正在前台展示"
          : saved.enabled
            ? "活动已开启，但截止时间已过，前台不会展示"
            : "活动已关闭，前台不再展示征集入口",
      );
    } catch (e) {
      setError(errMsg(e, "保存活动配置失败"));
    } finally {
      setBusyKey(null);
    }
  };

  const coverage = summary && summary.total > 0 ? (summary.themed / summary.total) * 100 : 0;
  const themes = summary?.themes ?? [];
  const campaign = summary?.campaign;
  const poemTotalPages = poems ? Math.max(1, Math.ceil(poems.total / PAGE_SIZE)) : 1;
  const suggestionTotalPages = suggestions ? Math.max(1, Math.ceil(suggestions.total / PAGE_SIZE)) : 1;
  const topDistribution = (summary?.distribution ?? []).slice(0, 10);
  const maxDist = Math.max(1, ...topDistribution.map((d) => d.count));

  if (loading) {
    return (
      <Panel title="诗词主题修复">
        <p className="text-sm" style={{ color: "var(--color-text-muted)" }}>加载中...</p>
      </Panel>
    );
  }

  return (
    <div className="mb-6 space-y-4">
      {/* ── 头部 + 覆盖率 ── */}
      <Panel title="诗词主题修复（theme 源数据债）">
        <p className="text-xs mb-4" style={{ color: "var(--color-text-muted)" }}>
          诗词库部分条目缺少主题标签。可在此直接标注（受控词表），或开启「补主题」活动让用户提交建议、管理员审核后入库。
        </p>

        {error && (
          <p className="text-sm mb-3" style={{ color: "var(--color-danger)" }}>
            {error}
          </p>
        )}
        {notice && (
          <p className="text-sm mb-3" style={{ color: "var(--color-success)" }}>
            {notice}
          </p>
        )}

        <div className="grid grid-cols-2 md:grid-cols-6 gap-4 mb-4">
          <Metric label="诗词总数" value={formatNumber(summary?.total)} />
          <Metric label="已有主题" value={formatNumber(summary?.themed)} color="var(--color-success)" />
          <Metric label="待补主题" value={formatNumber(summary?.missing)} color="var(--color-warning)" />
          <Metric label="主题覆盖率" value={`${coverage.toFixed(1)}%`} />
          <Metric label="待审征集" value={formatNumber(summary?.pending_suggestions)} color="var(--color-warning)" />
          <Metric label="参与用户" value={formatNumber(summary?.contributors)} />
        </div>

        <div
          className="h-3 rounded-full overflow-hidden mb-1"
          style={{ backgroundColor: "var(--color-bg-surface)" }}
        >
          <div
            className="h-full rounded-full transition-all"
            style={{ width: `${Math.min(coverage, 100)}%`, backgroundColor: "var(--color-primary)" }}
          />
        </div>
        <p className="text-xs" style={{ color: "var(--color-text-muted)" }}>
          已标注 {formatNumber(summary?.themed)} / {formatNumber(summary?.total)} 首 · 征集通过{" "}
          {formatNumber(summary?.approved_suggestions)} 条 · 驳回{" "}
          {formatNumber(summary?.rejected_suggestions)} 条
        </p>

        {topDistribution.length > 0 && (
          <div className="mt-4 pt-4" style={{ borderTop: "1px solid var(--color-border)" }}>
            <p className="text-xs mb-2" style={{ color: "var(--color-text-muted)" }}>
              主题分布（Top {topDistribution.length}）
            </p>
            <div className="space-y-1.5">
              {topDistribution.map((row) => (
                <div key={row.name} className="flex items-center gap-2">
                  <span className="text-xs w-20 shrink-0" style={{ color: "var(--color-text-secondary)" }}>
                    {row.name}
                  </span>
                  <div
                    className="flex-1 h-2 rounded-full overflow-hidden"
                    style={{ backgroundColor: "var(--color-bg-surface)" }}
                  >
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.max((row.count / maxDist) * 100, 1)}%`,
                        backgroundColor: "var(--color-primary)",
                        opacity: 0.75,
                      }}
                    />
                  </div>
                  <span className="text-xs w-14 text-right" style={{ color: "var(--color-text-primary)" }}>
                    {formatNumber(row.count)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </Panel>

      {/* ── 活动配置 ── */}
      <Panel title="「补主题」活动征集配置">
        <div className="flex flex-wrap items-center gap-4 mb-4">
          <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: "var(--color-text-primary)" }}>
            <input
              type="checkbox"
              checked={campaignEnabled}
              onChange={(e) => setCampaignEnabled(e.target.checked)}
            />
            开启活动（前台诗词页展示征集入口）
          </label>
          <span
            className="text-xs px-2 py-0.5 rounded"
            style={{
              backgroundColor: campaign?.active
                ? "var(--color-success)"
                : "var(--color-bg-surface)",
              color: campaign?.active ? "#fff" : "var(--color-text-muted)",
            }}
          >
            {campaign?.active ? "前台展示中" : campaign?.enabled ? "已开启但已过截止时间" : "未开启"}
          </span>
          {campaign?.updated_at && (
            <span className="text-xs" style={{ color: "var(--color-text-muted)" }}>
              上次保存：{campaign.updated_at.slice(0, 19).replace("T", " ")} UTC
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
          <div>
            <p className="text-xs mb-1" style={{ color: "var(--color-text-muted)" }}>活动标题（最多 80 字）</p>
            <input
              type="text"
              value={campaignTitle}
              maxLength={80}
              onChange={(e) => setCampaignTitle(e.target.value)}
              placeholder="为诗词补上主题"
              className="w-full px-3 py-2 text-sm rounded-lg border outline-none"
              style={inputStyle}
            />
          </div>
          <div>
            <p className="text-xs mb-1" style={{ color: "var(--color-text-muted)" }}>
              截止时间（留空表示长期开放，按本地时间填写）
            </p>
            <input
              type="datetime-local"
              value={campaignEndsAt}
              onChange={(e) => setCampaignEndsAt(e.target.value)}
              className="w-full px-3 py-2 text-sm rounded-lg border outline-none"
              style={inputStyle}
            />
          </div>
        </div>
        <div className="mb-3">
          <p className="text-xs mb-1" style={{ color: "var(--color-text-muted)" }}>活动说明（最多 240 字）</p>
          <textarea
            value={campaignSubtitle}
            maxLength={240}
            rows={2}
            onChange={(e) => setCampaignSubtitle(e.target.value)}
            placeholder="从主题标签开始，帮每一首诗找到它的位置。"
            className="w-full px-3 py-2 text-sm rounded-lg border outline-none resize-y"
            style={inputStyle}
          />
        </div>
        <button
          onClick={handleSaveCampaign}
          disabled={busyKey === "campaign"}
          className="px-4 py-2 text-sm rounded-lg text-white cursor-pointer border-none disabled:opacity-40"
          style={{ backgroundColor: "var(--color-primary)" }}
        >
          {busyKey === "campaign" ? "保存中..." : "保存活动配置"}
        </button>
      </Panel>

      {/* ── 待补诗词 / 征集审核 ── */}
      <Panel title="修复队列">
        <div className="flex items-center gap-2 mb-4">
          {(
            [
              ["poems", `待补诗词（${formatNumber(summary?.missing)}）`],
              ["suggestions", `用户征集审核（${formatNumber(summary?.pending_suggestions)} 待审）`],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className="px-3 py-1.5 text-xs rounded border-none cursor-pointer transition-colors"
              style={{
                backgroundColor: tab === key ? "var(--color-primary)" : "var(--color-bg-surface)",
                color: tab === key ? "#fff" : "var(--color-text-secondary)",
              }}
            >
              {label}
            </button>
          ))}
        </div>

        {/* 待补诗词 */}
        {tab === "poems" && (
          <div>
            <div className="flex gap-2 mb-3">
              <input
                type="text"
                value={queryInput}
                onChange={(e) => setQueryInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    setQuery(queryInput.trim());
                    setPoemPage(1);
                    void loadPoems(1, queryInput.trim());
                  }
                }}
                placeholder="搜索标题、作者或正文..."
                className="flex-1 px-3 py-1.5 text-sm rounded-lg border outline-none"
                style={inputStyle}
              />
              <button
                onClick={() => {
                  setQuery(queryInput.trim());
                  setPoemPage(1);
                  void loadPoems(1, queryInput.trim()).catch((e) => setError(errMsg(e, "搜索失败")));
                }}
                className="px-3 py-1.5 text-sm rounded-lg text-white cursor-pointer border-none"
                style={{ backgroundColor: "var(--color-primary)" }}
              >
                搜索
              </button>
              {query && (
                <button
                  onClick={() => {
                    setQueryInput("");
                    setQuery("");
                    setPoemPage(1);
                    void loadPoems(1, "").catch((e) => setError(errMsg(e, "加载失败")));
                  }}
                  className="px-3 py-1.5 text-sm rounded-lg border cursor-pointer"
                  style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
                >
                  清除
                </button>
              )}
            </div>

            <div className="space-y-2">
              {(poems?.items ?? []).map((poem) => (
                <div
                  key={poem.id}
                  className="rounded-lg p-3"
                  style={{ backgroundColor: "var(--color-bg-surface)" }}
                >
                  <div className="flex items-start justify-between gap-3 mb-1">
                    <div className="min-w-0">
                      <span className="text-sm font-medium" style={{ color: "var(--color-text-primary)" }}>
                        {poem.title}
                      </span>
                      <span className="text-xs ml-2" style={{ color: "var(--color-text-secondary)" }}>
                        {poem.dynasty} · {poem.author} · #{poem.id}
                      </span>
                    </div>
                    {poem.suggestion_count > 0 && (
                      <span
                        className="text-xs px-1.5 py-0.5 rounded shrink-0"
                        style={{ backgroundColor: "var(--color-warning)", color: "#fff" }}
                      >
                        {poem.suggestion_count} 条征集
                      </span>
                    )}
                  </div>
                  <p className="text-xs leading-relaxed mb-2 line-clamp-2" style={{ color: "var(--color-text-muted)" }}>
                    {poem.content_preview}
                  </p>
                  <div className="flex items-center gap-2">
                    <select
                      value={draftThemes[poem.id] ?? ""}
                      onChange={(e) =>
                        setDraftThemes((prev) => ({ ...prev, [poem.id]: e.target.value }))
                      }
                      className="px-2 py-1 text-xs rounded border outline-none"
                      style={inputStyle}
                    >
                      <option value="">选择主题...</option>
                      {themes.map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                    </select>
                    <button
                      onClick={() => handleAssignTheme(poem)}
                      disabled={busyKey === `poem-${poem.id}` || !draftThemes[poem.id]}
                      className="px-3 py-1 text-xs rounded text-white cursor-pointer border-none disabled:opacity-40"
                      style={{ backgroundColor: "var(--color-primary)" }}
                    >
                      {busyKey === `poem-${poem.id}` ? "保存中..." : "标注主题"}
                    </button>
                  </div>
                </div>
              ))}
              {(poems?.items ?? []).length === 0 && (
                <p className="text-sm py-4 text-center" style={{ color: "var(--color-text-muted)" }}>
                  {query ? "没有匹配的待补诗词" : "所有诗词都已有主题 🎉"}
                </p>
              )}
            </div>

            {poems && poems.total > PAGE_SIZE && (
              <div className="flex items-center justify-center gap-2 mt-3">
                <button
                  onClick={() => {
                    const p = Math.max(1, poemPage - 1);
                    setPoemPage(p);
                    void loadPoems(p, query).catch((e) => setError(errMsg(e, "加载失败")));
                  }}
                  disabled={poemPage <= 1}
                  className="px-3 py-1 text-xs rounded border cursor-pointer disabled:opacity-30"
                  style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
                >
                  上一页
                </button>
                <span className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                  {poemPage} / {poemTotalPages} 页 · 共 {formatNumber(poems.total)} 首待补
                </span>
                <button
                  onClick={() => {
                    const p = Math.min(poemTotalPages, poemPage + 1);
                    setPoemPage(p);
                    void loadPoems(p, query).catch((e) => setError(errMsg(e, "加载失败")));
                  }}
                  disabled={poemPage >= poemTotalPages}
                  className="px-3 py-1 text-xs rounded border cursor-pointer disabled:opacity-30"
                  style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
                >
                  下一页
                </button>
              </div>
            )}
          </div>
        )}

        {/* 征集审核 */}
        {tab === "suggestions" && (
          <div>
            <div className="flex items-center gap-2 mb-3">
              {(
                [
                  ["pending", "待审核"],
                  ["approved", "已通过"],
                  ["rejected", "已驳回"],
                  ["all", "全部"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  onClick={() => {
                    setSuggestionStatus(key);
                    setSuggestionPage(1);
                    void loadSuggestions(key, 1).catch((e) => setError(errMsg(e, "加载失败")));
                  }}
                  className="px-2.5 py-1 text-xs rounded-full border cursor-pointer"
                  style={{
                    backgroundColor: suggestionStatus === key ? "var(--color-primary)" : "transparent",
                    color: suggestionStatus === key ? "#fff" : "var(--color-text-secondary)",
                    borderColor: suggestionStatus === key ? "var(--color-primary)" : "var(--color-border)",
                  }}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="space-y-2">
              {(suggestions?.items ?? []).map((item) => (
                <div
                  key={item.id}
                  className="rounded-lg p-3"
                  style={{ backgroundColor: "var(--color-bg-surface)" }}
                >
                  <div className="flex items-start justify-between gap-3 mb-1">
                    <div className="min-w-0">
                      <span className="text-sm font-medium" style={{ color: "var(--color-text-primary)" }}>
                        《{item.poem_title}》
                      </span>
                      <span className="text-xs ml-2" style={{ color: "var(--color-text-secondary)" }}>
                        {item.poem_dynasty} · {item.poem_author} · #{item.poem_id}
                      </span>
                    </div>
                    <span
                      className="text-xs px-1.5 py-0.5 rounded shrink-0"
                      style={{
                        backgroundColor:
                          item.status === "pending"
                            ? "var(--color-warning)"
                            : item.status === "approved"
                              ? "var(--color-success)"
                              : "var(--color-bg-card)",
                        color: item.status === "rejected" ? "var(--color-text-muted)" : "#fff",
                      }}
                    >
                      {STATUS_LABELS[item.status] ?? item.status}
                    </span>
                  </div>
                  <p className="text-xs leading-relaxed mb-2" style={{ color: "var(--color-text-muted)" }}>
                    {item.content_preview}
                  </p>
                  <div className="flex flex-wrap items-center gap-2 mb-2 text-xs">
                    <span style={{ color: "var(--color-text-secondary)" }}>建议主题：</span>
                    <span
                      className="px-2 py-0.5 rounded"
                      style={{ backgroundColor: "var(--color-primary-light)", color: "var(--color-primary)" }}
                    >
                      {item.theme}
                    </span>
                    {item.poem_theme && (
                      <span style={{ color: "var(--color-text-muted)" }}>
                        （当前主题：{item.poem_theme}）
                      </span>
                    )}
                    <span style={{ color: "var(--color-text-muted)" }}>
                      · {item.user_name || item.user_email || item.user_id || "匿名用户"}
                    </span>
                    <span style={{ color: "var(--color-text-muted)" }}>
                      · {item.created_at?.slice(0, 16).replace("T", " ")}
                    </span>
                  </div>
                  {item.note && (
                    <p className="text-xs mb-2" style={{ color: "var(--color-text-secondary)" }}>
                      补充说明：{item.note}
                    </p>
                  )}
                  {item.status === "pending" && (
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleReview(item, "approve")}
                        disabled={busyKey === `sug-${item.id}`}
                        className="px-3 py-1 text-xs rounded text-white cursor-pointer border-none disabled:opacity-40"
                        style={{ backgroundColor: "var(--color-success)" }}
                      >
                        {busyKey === `sug-${item.id}` ? "处理中..." : "通过并写入主题"}
                      </button>
                      <button
                        onClick={() => handleReview(item, "reject")}
                        disabled={busyKey === `sug-${item.id}`}
                        className="px-3 py-1 text-xs rounded border cursor-pointer disabled:opacity-40"
                        style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
                      >
                        驳回
                      </button>
                    </div>
                  )}
                </div>
              ))}
              {(suggestions?.items ?? []).length === 0 && (
                <p className="text-sm py-4 text-center" style={{ color: "var(--color-text-muted)" }}>
                  {suggestionStatus === "pending" ? "暂无待审核的用户征集" : "暂无记录"}
                </p>
              )}
            </div>

            {suggestions && suggestions.total > PAGE_SIZE && (
              <div className="flex items-center justify-center gap-2 mt-3">
                <button
                  onClick={() => {
                    const p = Math.max(1, suggestionPage - 1);
                    setSuggestionPage(p);
                    void loadSuggestions(suggestionStatus, p).catch((e) => setError(errMsg(e, "加载失败")));
                  }}
                  disabled={suggestionPage <= 1}
                  className="px-3 py-1 text-xs rounded border cursor-pointer disabled:opacity-30"
                  style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
                >
                  上一页
                </button>
                <span className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                  {suggestionPage} / {suggestionTotalPages} 页 · 共 {formatNumber(suggestions.total)} 条
                </span>
                <button
                  onClick={() => {
                    const p = Math.min(suggestionTotalPages, suggestionPage + 1);
                    setSuggestionPage(p);
                    void loadSuggestions(suggestionStatus, p).catch((e) => setError(errMsg(e, "加载失败")));
                  }}
                  disabled={suggestionPage >= suggestionTotalPages}
                  className="px-3 py-1 text-xs rounded border cursor-pointer disabled:opacity-30"
                  style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
                >
                  下一页
                </button>
              </div>
            )}
          </div>
        )}
      </Panel>
    </div>
  );
}
