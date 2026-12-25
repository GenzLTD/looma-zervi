/**
 * Poetry - Browse, search, and discover classical Chinese poems.
 * Owner: Jason
 *
 * Features:
 *   - Semantic search via ChromaDB vector
 *   - Browse/filter by dynasty, author, theme
 *   - Random discovery mode
 *   - Poem detail view with full content
 *
 * Uses SaaS brand tokens + Tailwind utility classes.
 */
import { useState, useEffect, useCallback } from "react";
import { Link } from "react-router-dom";
import { createSaasApiClient } from "../../api/saasApiClient";
import { IS_OVERSEAS } from "../../config/region";

interface Poem {
  id: number;
  title: string;
  author: string;
  dynasty: string;
  theme: string;
  content_preview?: string;
  content?: string;
  tags?: string;
}

interface BrowseResult {
  items: Poem[];
  total: number;
  page: number;
  per_page: number;
}

interface SearchResult {
  results: {
    title: string;
    author: string;
    dynasty: string;
    content: string;
    theme: string;
  }[];
  query: string;
  count: number;
}

interface PoetryStats {
  total: number;
  dynasties: { name: string; count: number }[];
  themes: { name: string; count: number }[];
}

interface ThemeCount {
  name: string;
  count: number;
}

interface CampaignProgress {
  total: number;
  themed: number;
  missing: number;
  pending_suggestions: number;
  approved_suggestions: number;
  rejected_suggestions: number;
  contributors: number;
}

interface ThemeCampaign {
  enabled: boolean;
  configured: boolean;
  title: string;
  subtitle: string;
  ends_at: string;
  updated_at: string;
  progress: CampaignProgress;
  themes: ThemeCount[];
}

interface CampaignPoem {
  id: number;
  title: string;
  author: string;
  dynasty: string;
  theme: string;
  content: string;
}

interface CampaignSuggestion {
  id: number;
  theme: string;
  note: string;
  status: string;
  created_at: string;
  reviewed_at: string | null;
}

interface CampaignNextResponse {
  poem: CampaignPoem | null;
  completed: boolean;
  my_suggestion: CampaignSuggestion | null;
}

interface MyThemeSuggestion {
  id: number;
  poem_id: number;
  theme: string;
  note: string | null;
  status: string;
  created_at: string;
  reviewed_at: string | null;
  poem_title: string;
  poem_author: string;
  poem_dynasty: string;
}

type ViewMode = "browse" | "search" | "discover" | "theme";

const MODE_LABELS: Record<ViewMode, string> = {
  browse: "浏览",
  search: "搜索",
  discover: "发现",
  theme: "补主题",
};

const SUGGESTION_STATUS_LABELS: Record<string, string> = {
  pending: "待审核",
  approved: "已通过",
  rejected: "已驳回",
};

function apiErrMsg(e: unknown, fallback: string): string {
  const err = e as { message?: string; body?: { message?: string } };
  return err?.body?.message || err?.message || fallback;
}

export default function Poetry() {
  // Core state
  const [mode, setMode] = useState<ViewMode>("browse");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResult | null>(null);
  const [browseResult, setBrowseResult] = useState<BrowseResult | null>(null);
  const [randomPoems, setRandomPoems] = useState<Poem[]>([]);
  const [stats, setStats] = useState<PoetryStats | null>(null);

  // Filters
  const [dynastyFilter, setDynastyFilter] = useState<string | null>(null);
  const [authorFilter, _setAuthorFilter] = useState<string>("");
  const [themeFilter, _setThemeFilter] = useState<string | null>(null);
  const [page, setPage] = useState(1);

  // Detail modal
  const [selectedPoem, setSelectedPoem] = useState<Poem | null>(null);
  const [poemDetail, setPoemDetail] = useState<Poem | null>(null);

  // Loading states
  const [loading, setLoading] = useState(false);

  // 「补主题」活动
  const [campaign, setCampaign] = useState<ThemeCampaign | null>(null);
  const [campaignPoem, setCampaignPoem] = useState<CampaignPoem | null>(null);
  const [campaignCompleted, setCampaignCompleted] = useState(false);
  const [campaignLoading, setCampaignLoading] = useState(false);
  const [campaignSubmitting, setCampaignSubmitting] = useState(false);
  const [campaignTheme, setCampaignTheme] = useState("");
  const [campaignNote, setCampaignNote] = useState("");
  const [campaignError, setCampaignError] = useState<string | null>(null);
  const [campaignNotice, setCampaignNotice] = useState<string | null>(null);
  const [mySuggestions, setMySuggestions] = useState<MyThemeSuggestion[] | null>(null);
  const [showMine, setShowMine] = useState(false);

  const api = useCallback(
    () => createSaasApiClient(),
    [],
  );

  const refreshCampaign = useCallback(async () => {
    try {
      const c = await api().get<ThemeCampaign>("/v1/poetry/theme-campaign");
      setCampaign(c);
      return c;
    } catch {
      return null;
    }
  }, [api]);

  // Load stats + campaign on mount
  useEffect(() => {
    api()
      .get<PoetryStats>("/v1/poetry/stats")
      .then(setStats)
      .catch(() => {});
    void refreshCampaign();
  }, [api, refreshCampaign]);

  const fetchNextCampaignPoem = useCallback(
    async (excludeId?: number) => {
      setCampaignLoading(true);
      setCampaignError(null);
      try {
        const params: Record<string, string | number> = {};
        if (excludeId) params.exclude = excludeId;
        const res = await api().get<CampaignNextResponse>(
          "/v1/poetry/theme-campaign/next",
          params,
        );
        setCampaignPoem(res.poem);
        setCampaignCompleted(res.completed);
        setCampaignTheme(res.my_suggestion?.theme ?? "");
        setCampaignNote(res.my_suggestion?.note ?? "");
        void refreshCampaign();
      } catch (e) {
        const status = (e as { status?: number })?.status;
        if (status === 403) {
          setCampaignError("主题征集活动暂未开放");
          void refreshCampaign();
        } else {
          setCampaignError(apiErrMsg(e, "加载待补诗词失败"));
        }
      } finally {
        setCampaignLoading(false);
      }
    },
    [api, refreshCampaign],
  );

  const openThemeMode = useCallback(() => {
    setMode("theme");
    setCampaignNotice(null);
    setCampaignError(null);
    if (!campaignPoem && !campaignCompleted) {
      void fetchNextCampaignPoem();
    }
  }, [campaignPoem, campaignCompleted, fetchNextCampaignPoem]);

  const submitCampaignTheme = useCallback(async () => {
    if (!campaignPoem) return;
    if (!campaignTheme) {
      setCampaignError("请先选择一个主题");
      return;
    }
    setCampaignSubmitting(true);
    setCampaignError(null);
    setCampaignNotice(null);
    try {
      const res = await api().post<{ message?: string }>(
        `/v1/poetry/poems/${campaignPoem.id}/theme-suggestions`,
        { theme: campaignTheme, note: campaignNote.trim() },
      );
      setCampaignNotice(res?.message || "已提交，等待管理员审核");
      await fetchNextCampaignPoem(campaignPoem.id);
    } catch (e) {
      const status = (e as { status?: number })?.status;
      if (status === 401) {
        setCampaignError("请先登录后再提交主题建议");
      } else if (status === 409) {
        setCampaignError("这首诗已被标注主题，换一首试试");
        await fetchNextCampaignPoem(campaignPoem.id);
      } else {
        setCampaignError(apiErrMsg(e, "提交失败，请稍后再试"));
      }
    } finally {
      setCampaignSubmitting(false);
    }
  }, [api, campaignPoem, campaignTheme, campaignNote, fetchNextCampaignPoem]);

  const loadMySuggestions = useCallback(async () => {
    try {
      const res = await api().get<{ items: MyThemeSuggestion[] }>(
        "/v1/poetry/theme-suggestions/mine",
      );
      setMySuggestions(res.items);
    } catch (e) {
      setCampaignError(apiErrMsg(e, "加载我的补主题记录失败"));
    }
  }, [api]);

  const toggleMine = useCallback(() => {
    setShowMine((prev) => {
      const next = !prev;
      if (next) void loadMySuggestions();
      return next;
    });
  }, [loadMySuggestions]);

  // Browse when filters change
  const fetchBrowse = useCallback(
    async (p: number) => {
      setLoading(true);
      try {
        const params: Record<string, string | number> = { page: p, per_page: 20 };
        if (dynastyFilter) params.dynasty = dynastyFilter;
        if (authorFilter) params.author = authorFilter;
        if (themeFilter) params.theme = themeFilter;

        const result = await api().get<BrowseResult>("/v1/poetry/browse", params);
        setBrowseResult(result);
        setPage(p);
      } catch (e) {
        console.error("Browse failed:", e);
      } finally {
        setLoading(false);
      }
    },
    [api, dynastyFilter, authorFilter, themeFilter]
  );

  // Initial browse load
  useEffect(() => {
    if (mode === "browse") fetchBrowse(1);
  }, [mode, dynastyFilter, themeFilter, fetchBrowse]);

  // Search
  const handleSearch = useCallback(async () => {
    if (!searchQuery.trim()) return;
    setLoading(true);
    try {
      const result = await api().get<SearchResult>("/v1/poetry/search", {
        q: searchQuery,
        n: 5,
      });
      setSearchResults(result);
      setMode("search");
    } catch (e) {
      console.error("Search failed:", e);
    } finally {
      setLoading(false);
    }
  }, [api, searchQuery]);

  // Random discovery
  const fetchRandom = useCallback(async () => {
    setLoading(true);
    try {
      const result = await api().get<{ results: Poem[]; count: number }>(
        "/v1/poetry/random",
        { count: 6 }
      );
      setRandomPoems(result.results);
      setMode("discover");
    } catch (e) {
      console.error("Random failed:", e);
    } finally {
      setLoading(false);
    }
  }, [api]);

  // Poem detail
  const fetchDetail = useCallback(
    async (poemId: number) => {
      try {
        const poem = await api().get<Poem>(`/v1/poetry/${poemId}`);
        setPoemDetail(poem);
      } catch (e) {
        console.error("Detail fetch failed:", e);
      }
    },
    [api]
  );

  const handlePoemClick = (poem: Poem) => {
    setSelectedPoem(poem);
    fetchDetail(poem.id);
  };

  const closeDetail = () => {
    setSelectedPoem(null);
    setPoemDetail(null);
  };

  // Dynasty chips from stats
  const dynastyChips = stats?.dynasties.slice(0, 8) || [];

  return (
    <div className="max-w-5xl mx-auto">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 mb-1">
        <h1
          className="text-2xl font-bold"
          style={{ color: "var(--color-text-primary)" }}
        >
          诗词文库
        </h1>
        {IS_OVERSEAS && (
          <Link
            to="/poetry/challenge"
            className="text-sm shrink-0 no-underline px-3 py-1.5 rounded-lg text-white"
            style={{ backgroundColor: "var(--color-primary)" }}
          >
            Translate Challenge
          </Link>
        )}
      </div>
      <p
        className="text-sm mb-5"
        style={{ color: "var(--color-text-secondary)" }}
      >
        {stats
          ? `收录 ${stats.total.toLocaleString()} 诗词，${stats.dynasties.length} 个朝代`
          : "浏览与搜索古典诗词"}
      </p>

      {/* 「补主题」活动横幅 */}
      {campaign?.enabled && (
        <div
          className="rounded-lg p-4 mb-5"
          style={{
            backgroundColor: "var(--color-primary-light)",
            border: "1px solid var(--color-primary)",
          }}
        >
          <div className="flex items-start justify-between gap-4 flex-wrap">
            <div className="min-w-0">
              <h2 className="text-base font-bold mb-1" style={{ color: "var(--color-primary)" }}>
                {campaign.title || "为诗词补上主题"}
              </h2>
              <p className="text-xs mb-2" style={{ color: "var(--color-text-secondary)" }}>
                {campaign.subtitle || "从主题标签开始，帮每一首诗找到它的位置。"}
              </p>
              <p className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                已标注 {campaign.progress.themed.toLocaleString()} /{" "}
                {campaign.progress.total.toLocaleString()} 首
                {" · "}还差 {campaign.progress.missing.toLocaleString()} 首
                {" · "}
                {campaign.progress.contributors.toLocaleString()} 人参与
                {campaign.ends_at && ` · 截止 ${campaign.ends_at.slice(0, 10)}`}
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={openThemeMode}
                className="px-4 py-2 text-sm rounded-lg text-white cursor-pointer border-none"
                style={{ backgroundColor: "var(--color-primary)" }}
              >
                我来补一个
              </button>
              <button
                onClick={toggleMine}
                className="px-3 py-2 text-xs rounded-lg border cursor-pointer bg-transparent"
                style={{
                  borderColor: "var(--color-primary)",
                  color: "var(--color-primary)",
                }}
              >
                {showMine ? "收起我的记录" : "我的记录"}
              </button>
            </div>
          </div>

          {showMine && (
            <div
              className="mt-3 pt-3 space-y-1.5"
              style={{ borderTop: "1px solid var(--color-border)" }}
            >
              {mySuggestions === null ? (
                <p className="text-xs" style={{ color: "var(--color-text-muted)" }}>加载中...</p>
              ) : mySuggestions.length === 0 ? (
                <p className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                  你还没有提交过主题建议，点「我来补一个」开始吧。
                </p>
              ) : (
                mySuggestions.map((s) => (
                  <div key={s.id} className="flex items-center justify-between gap-3 text-xs">
                    <span
                      className="truncate"
                      style={{ color: "var(--color-text-primary)" }}
                    >
                      《{s.poem_title}》 · {s.poem_dynasty} · {s.poem_author}
                    </span>
                    <span className="flex items-center gap-2 shrink-0">
                      <span style={{ color: "var(--color-primary)" }}>{s.theme}</span>
                      <span
                        style={{
                          color:
                            s.status === "approved"
                              ? "var(--color-success)"
                              : s.status === "rejected"
                                ? "var(--color-text-muted)"
                                : "var(--color-warning)",
                        }}
                      >
                        {SUGGESTION_STATUS_LABELS[s.status] ?? s.status}
                      </span>
                    </span>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}

      {/* Mode switcher + Search */}
      <div
        className="flex items-center gap-3 mb-5 rounded-lg p-4"
        style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
      >
        <div
          className="flex rounded-md overflow-hidden border text-xs shrink-0"
          style={{ borderColor: "var(--color-border)" }}
        >
          {(
            [
              "browse",
              "search",
              "discover",
              ...(campaign?.enabled ? (["theme"] as ViewMode[]) : []),
            ] as ViewMode[]
          ).map((m) => (
            <button
              key={m}
              onClick={() => {
                if (m === "theme") {
                  openThemeMode();
                  return;
                }
                setMode(m);
                if (m === "discover") fetchRandom();
              }}
              className="px-3 py-1.5 border-none cursor-pointer transition-colors"
              style={{
                backgroundColor: mode === m ? "var(--color-primary)" : "transparent",
                color: mode === m ? "#fff" : "var(--color-text-secondary)",
              }}
            >
              {MODE_LABELS[m]}
            </button>
          ))}
        </div>

        {/* Search input */}
        <div className="flex flex-1 gap-2">
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSearch()}
            placeholder="输入诗词名、作者或关键词..."
            className="flex-1 px-4 py-2 text-sm rounded-lg border outline-none"
            style={{
              borderColor: "var(--color-border)",
              color: "var(--color-text-primary)",
            }}
            onFocus={(e) => (e.target.style.borderColor = "var(--color-primary)")}
            onBlur={(e) => (e.target.style.borderColor = "var(--color-border)")}
          />
          <button
            onClick={handleSearch}
            disabled={loading}
            className="px-4 py-2 text-sm rounded-lg text-white cursor-pointer border-none shrink-0 disabled:opacity-40"
            style={{ backgroundColor: "var(--color-primary)" }}
          >
            {loading ? "搜索中..." : "搜索"}
          </button>
        </div>
      </div>

      {/* Dynasty filter chips */}
      {mode === "browse" && dynastyChips.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-4">
          <button
            onClick={() => setDynastyFilter(null)}
            className="px-3 py-1 text-xs rounded-full border cursor-pointer transition-colors"
            style={{
              backgroundColor: dynastyFilter === null ? "var(--color-primary)" : "transparent",
              color: dynastyFilter === null ? "#fff" : "var(--color-text-secondary)",
              borderColor: dynastyFilter === null ? "var(--color-primary)" : "var(--color-border)",
            }}
          >
            全部
          </button>
          {dynastyChips.map((d) => (
            <button
              key={d.name}
              onClick={() => setDynastyFilter(d.name === dynastyFilter ? null : d.name)}
              className="px-3 py-1 text-xs rounded-full border cursor-pointer transition-colors"
              style={{
                backgroundColor: dynastyFilter === d.name ? "var(--color-primary)" : "transparent",
                color: dynastyFilter === d.name ? "#fff" : "var(--color-text-secondary)",
                borderColor: dynastyFilter === d.name ? "var(--color-primary)" : "var(--color-border)",
              }}
            >
              {d.name} ({d.count.toLocaleString()})
            </button>
          ))}
        </div>
      )}

      {/* Content area */}
      {/* BROWSE MODE */}
      {mode === "browse" && browseResult && (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 mb-4">
            {browseResult.items.map((poem) => (
              <div
                key={poem.id}
                onClick={() => handlePoemClick(poem)}
                className="rounded-lg p-4 cursor-pointer transition-shadow hover:shadow-md"
                style={{
                  backgroundColor: "var(--color-bg-card)",
                  boxShadow: "var(--shadow-sm)",
                  borderLeft: "3px solid var(--color-primary)",
                }}
              >
                <h3
                  className="text-sm font-bold mb-1"
                  style={{ color: "var(--color-text-primary)" }}
                >
                  {poem.title}
                </h3>
                <p className="text-xs mb-2" style={{ color: "var(--color-text-secondary)" }}>
                  {poem.dynasty} · {poem.author}
                </p>
                <p
                  className="text-xs leading-relaxed"
                  style={{ color: "var(--color-text-muted)" }}
                >
                  {poem.content_preview}
                </p>
              </div>
            ))}
          </div>

          {/* Pagination */}
          {browseResult.total > browseResult.per_page && (
            <div className="flex items-center justify-center gap-2 mt-4">
              <button
                onClick={() => fetchBrowse(page - 1)}
                disabled={page <= 1}
                className="px-3 py-1 text-sm rounded border cursor-pointer disabled:opacity-30"
                style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
              >
                上一页
              </button>
              <span className="text-sm" style={{ color: "var(--color-text-muted)" }}>
                {page} / {Math.ceil(browseResult.total / browseResult.per_page)} 页
                · 共 {browseResult.total.toLocaleString()} 首
              </span>
              <button
                onClick={() => fetchBrowse(page + 1)}
                disabled={page >= Math.ceil(browseResult.total / browseResult.per_page)}
                className="px-3 py-1 text-sm rounded border cursor-pointer disabled:opacity-30"
                style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
              >
                下一页
              </button>
            </div>
          )}
        </>
      )}

      {/* SEARCH MODE */}
      {mode === "search" && searchResults && (
        <div className="space-y-3">
          <p className="text-sm" style={{ color: "var(--color-text-secondary)" }}>
            搜索 "{searchResults.query}" — 找到 {searchResults.count} 首
          </p>
          {searchResults.results.map((r, i) => (
            <div
              key={i}
              className="rounded-lg p-5"
              style={{
                backgroundColor: "var(--color-bg-card)",
                boxShadow: "var(--shadow-sm)",
              }}
            >
              <h3 className="text-base font-bold mb-1" style={{ color: "var(--color-text-primary)" }}>
                {r.title}
              </h3>
              <p className="text-xs mb-3" style={{ color: "var(--color-text-secondary)" }}>
                {r.dynasty} · {r.author} · {r.theme || "未分类"}
              </p>
              <div
                className="text-sm leading-loose whitespace-pre-wrap"
                style={{ color: "var(--color-text-primary)" }}
              >
                {r.content}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* DISCOVER MODE */}
      {mode === "discover" && randomPoems.length > 0 && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-medium" style={{ color: "var(--color-text-primary)" }}>
              随机发现
            </h2>
            <button
              onClick={fetchRandom}
              className="text-sm px-3 py-1 rounded border cursor-pointer"
              style={{
                borderColor: "var(--color-primary)",
                color: "var(--color-primary)",
              }}
            >
              再来一组 ⟳
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {randomPoems.map((poem) => (
              <div
                key={poem.id}
                onClick={() => handlePoemClick(poem)}
                className="rounded-lg p-5 cursor-pointer transition-shadow hover:shadow-md"
                style={{
                  backgroundColor: "var(--color-bg-card)",
                  boxShadow: "var(--shadow-sm)",
                }}
              >
                <h3 className="text-base font-bold mb-1" style={{ color: "var(--color-text-primary)" }}>
                  {poem.title}
                </h3>
                <p className="text-xs mb-3" style={{ color: "var(--color-text-secondary)" }}>
                  {poem.dynasty} · {poem.author}
                </p>
                <div
                  className="text-sm leading-loose whitespace-pre-wrap"
                  style={{ color: "var(--color-text-muted)" }}
                >
                  {poem.content_preview}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* THEME MODE — 补主题活动 */}
      {mode === "theme" && (
        <div
          className="rounded-lg p-5"
          style={{
            backgroundColor: "var(--color-bg-card)",
            boxShadow: "var(--shadow-sm)",
          }}
        >
          {campaignError && (
            <p className="text-sm mb-3" style={{ color: "var(--color-danger)" }}>
              {campaignError}
            </p>
          )}
          {campaignNotice && (
            <p className="text-sm mb-3" style={{ color: "var(--color-success)" }}>
              {campaignNotice}
            </p>
          )}

          {campaignLoading && !campaignPoem && (
            <div className="py-10 text-center text-sm" style={{ color: "var(--color-text-muted)" }}>
              正在挑选一首待补主题的诗词...
            </div>
          )}

          {!campaignLoading && campaignCompleted && !campaignPoem && (
            <div className="py-10 text-center">
              <p className="text-base mb-1" style={{ color: "var(--color-text-primary)" }}>
                所有诗词都已经有主题了
              </p>
              <p className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                感谢每一位参与补主题的用户
              </p>
            </div>
          )}

          {campaignPoem && (
            <>
              <div className="flex items-start justify-between gap-3 mb-1">
                <h2 className="text-xl font-bold" style={{ color: "var(--color-text-primary)" }}>
                  {campaignPoem.title}
                </h2>
                <span className="text-xs shrink-0" style={{ color: "var(--color-text-muted)" }}>
                  #{campaignPoem.id}
                </span>
              </div>
              <p className="text-sm mb-4" style={{ color: "var(--color-text-secondary)" }}>
                {campaignPoem.dynasty} · {campaignPoem.author}
                {campaignPoem.theme && ` · ${campaignPoem.theme}`}
              </p>

              <div
                className="text-base leading-loose whitespace-pre-wrap mb-5 p-4 rounded-lg max-h-[40vh] overflow-y-auto"
                style={{
                  backgroundColor: "var(--color-bg-surface)",
                  color: "var(--color-text-primary)",
                }}
              >
                {campaignPoem.content}
              </div>

              <p className="text-sm mb-2" style={{ color: "var(--color-text-secondary)" }}>
                你觉得这首诗属于哪个主题？
              </p>
              <div className="flex flex-wrap gap-2 mb-4">
                {(campaign?.themes ?? []).map((t) => {
                  const active = campaignTheme === t.name;
                  return (
                    <button
                      key={t.name}
                      onClick={() => setCampaignTheme(t.name)}
                      className="px-3 py-1.5 text-xs rounded-full border cursor-pointer transition-colors"
                      style={{
                        backgroundColor: active ? "var(--color-primary)" : "transparent",
                        color: active ? "#fff" : "var(--color-text-secondary)",
                        borderColor: active ? "var(--color-primary)" : "var(--color-border)",
                      }}
                    >
                      {t.name}
                    </button>
                  );
                })}
              </div>

              <p className="text-xs mb-1" style={{ color: "var(--color-text-muted)" }}>
                补充说明（可选，最多 200 字，帮助管理员审核）
              </p>
              <textarea
                value={campaignNote}
                maxLength={200}
                rows={2}
                onChange={(e) => setCampaignNote(e.target.value)}
                placeholder="例如：写羁旅途中思乡之情..."
                className="w-full px-3 py-2 text-sm rounded-lg border outline-none resize-y mb-4"
                style={{
                  borderColor: "var(--color-border)",
                  color: "var(--color-text-primary)",
                  backgroundColor: "transparent",
                }}
              />

              <div className="flex items-center gap-3">
                <button
                  onClick={submitCampaignTheme}
                  disabled={campaignSubmitting || !campaignTheme}
                  className="px-5 py-2 text-sm rounded-lg text-white cursor-pointer border-none disabled:opacity-40"
                  style={{ backgroundColor: "var(--color-primary)" }}
                >
                  {campaignSubmitting ? "提交中..." : "提交主题"}
                </button>
                <button
                  onClick={() => {
                    setCampaignNotice(null);
                    setCampaignError(null);
                    void fetchNextCampaignPoem(campaignPoem.id);
                  }}
                  disabled={campaignLoading}
                  className="px-4 py-2 text-sm rounded-lg border cursor-pointer bg-transparent disabled:opacity-40"
                  style={{
                    borderColor: "var(--color-border)",
                    color: "var(--color-text-secondary)",
                  }}
                >
                  换一首
                </button>
                <span className="text-xs" style={{ color: "var(--color-text-muted)" }}>
                  提交后由管理员审核，通过即写入诗库主题
                </span>
              </div>
            </>
          )}
        </div>
      )}

      {/* Empty state */}
      {mode === "browse" && !loading && browseResult && browseResult.items.length === 0 && (
        <div className="flex flex-col items-center py-12" style={{ color: "var(--color-text-muted)" }}>
          <span className="text-4xl opacity-20 mb-2">📖</span>
          <p className="mb-1">诗词文库正在筹备中</p>
          <p className="text-xs opacity-60">请稍后再来浏览经典诗词</p>
        </div>
      )}

      {/* Loading */}
      {loading && (
        <div className="flex items-center justify-center py-12" style={{ color: "var(--color-text-muted)" }}>
          <span className="text-sm">加载中...</span>
        </div>
      )}

      {/* Detail Modal */}
      {selectedPoem && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center"
          style={{ backgroundColor: "rgba(0,0,0,0.4)" }}
          onClick={closeDetail}
        >
          <div
            className="rounded-xl p-6 max-w-lg w-full mx-4 relative overflow-hidden"
            style={{
              backgroundColor: "var(--color-bg-card)",
              boxShadow: "var(--shadow-lg)",
            }}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Close button */}
            <button
              onClick={closeDetail}
              className="absolute top-3 right-3 text-lg bg-transparent border-none cursor-pointer"
              style={{ color: "var(--color-text-muted)" }}
            >
              ✕
            </button>

            <h2 className="text-xl font-bold mb-2" style={{ color: "var(--color-text-primary)" }}>
              {selectedPoem.title}
            </h2>
            <p className="text-sm mb-4" style={{ color: "var(--color-text-secondary)" }}>
              {selectedPoem.dynasty} · {selectedPoem.author}
              {selectedPoem.theme && ` · ${selectedPoem.theme}`}
            </p>

            {/* Full content */}
            <div
              className="text-base leading-loose whitespace-pre-wrap max-h-[60vh] overflow-y-auto"
              style={{ color: "var(--color-text-primary)" }}
            >
              {poemDetail?.content || selectedPoem.content_preview || "加载中..."}
            </div>

            {/* Tags */}
            {(poemDetail?.tags || selectedPoem.tags) && (
              <div className="flex flex-wrap gap-1 mt-4">
                {(poemDetail?.tags || selectedPoem.tags || "")
                  .split(",")
                  .filter(Boolean)
                  .map((tag) => (
                    <span
                      key={tag}
                      className="px-2 py-0.5 text-xs rounded"
                      style={{
                        backgroundColor: "var(--color-primary-light)",
                        color: "var(--color-primary)",
                      }}
                    >
                      {tag}
                    </span>
                  ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
