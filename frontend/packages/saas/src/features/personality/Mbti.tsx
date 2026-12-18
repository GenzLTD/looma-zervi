/**
 * MBTI 性格测评 — 自述文本推断性格倾向，需单独同意 mbti_analyze。
 */
import { useEffect, useMemo, useState } from "react";
import { createComplianceApi } from "@looma/shared-core";
import { createSaasApiClient } from "../../api/saasApiClient";
import { useConsent } from "../../compliance/useConsent";

const MIN_CHARS = 20;

interface DimensionRow {
  chosen?: string;
  pos_score?: number;
  neg_score?: number;
}

interface CareerMatch {
  industries?: string[];
  roles?: string[];
  strengths?: string[];
  growth_areas?: string[];
}

interface MbtiResult {
  status?: string;
  mbti_type?: string;
  description?: string;
  confidence?: number;
  dimensions?: Record<string, DimensionRow>;
  career_match?: CareerMatch | null;
  notice?: string;
  message?: string;
}

export default function Mbti() {
  const api = useMemo(() => createSaasApiClient(), []);
  const complianceApi = useMemo(() => createComplianceApi(api), [api]);
  const { ensureConsent, consentPrompt } = useConsent(() => api);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<MbtiResult | null>(null);
  const [granted, setGranted] = useState(false);

  useEffect(() => {
    void complianceApi.status().then((res) => {
      setGranted(Boolean(res.status.mbti_analyze));
    }).catch(() => setGranted(false));
  }, [complianceApi]);

  const submit = async () => {
    const body = text.trim();
    if (body.length < MIN_CHARS || busy) return;
    setBusy(true);
    setError(null);
    try {
      const allowed = await ensureConsent("mbti_analyze");
      if (!allowed) {
        setError("未授权时不会分析这段文字。");
        setGranted(false);
        return;
      }
      setGranted(true);
      const data = await api.post<MbtiResult>("/v1/mbti", { text: body });
      setResult(data);
    } catch (err) {
      const message = err instanceof Error ? err.message : "测评暂时没有连上";
      setError(message);
    } finally {
      setBusy(false);
    }
  };

  const dims = Object.entries(result?.dimensions || {});

  return (
    <div className="max-w-3xl mx-auto">
      {consentPrompt}
      <h1 className="text-2xl font-bold mb-2" style={{ color: "var(--color-text-primary)" }}>
        MBTI 性格测评
      </h1>
      <p className="text-sm mb-6" style={{ color: "var(--color-text-muted)" }}>
        允许分析您输入的文字以推断性格倾向（娱乐/参考用途）。当前：{granted ? "已授权" : "未授权"}。
      </p>

      <div
        className="rounded-lg p-4 mb-4"
        style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
      >
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={6}
          placeholder="写一段自述：做事风格、和人相处时更习惯什么、面对压力会怎么做。至少 20 个字。"
          className="w-full text-sm rounded border p-3"
          style={{ borderColor: "#e0e0e0", backgroundColor: "var(--color-bg-surface)" }}
        />
        <div className="flex items-center justify-between mt-3">
          <span className="text-xs" style={{ color: "var(--color-text-muted)" }}>
            {text.trim().length}/{MIN_CHARS}
          </span>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={busy || text.trim().length < MIN_CHARS}
            className="text-sm px-4 py-2 rounded text-white border-none cursor-pointer disabled:opacity-50"
            style={{ backgroundColor: "var(--color-primary)" }}
          >
            {busy ? "分析中…" : granted ? "开始分析" : "授权并分析"}
          </button>
        </div>
      </div>

      {error && (
        <p className="text-sm mb-4" style={{ color: "var(--color-danger)" }}>{error}</p>
      )}

      {result?.mbti_type && (
        <div
          className="rounded-lg p-4"
          style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
        >
          <div className="flex items-baseline justify-between gap-3 mb-2">
            <p className="text-2xl font-bold" style={{ color: "var(--color-primary)" }}>
              {result.mbti_type}
            </p>
            <span className="text-xs" style={{ color: "var(--color-text-muted)" }}>
              {result.description}
            </span>
          </div>
          {dims.length > 0 && (
            <ul className="space-y-2 mb-4">
              {dims.map(([name, row]) => {
                const pos = Number(row.pos_score || 0);
                const neg = Number(row.neg_score || 0);
                const total = Math.max(1, pos + neg);
                const width = Math.round((Math.max(pos, neg) / total) * 100);
                return (
                  <li key={name} className="flex items-center gap-2 text-xs">
                    <span className="w-10" style={{ color: "var(--color-text-muted)" }}>{name}</span>
                    <div className="flex-1 h-1.5 rounded-full" style={{ backgroundColor: "#e5e7eb" }}>
                      <div
                        className="h-1.5 rounded-full"
                        style={{ width: `${width}%`, backgroundColor: "var(--color-primary)" }}
                      />
                    </div>
                    <span className="w-6 text-right" style={{ color: "var(--color-text-secondary)" }}>
                      {row.chosen}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
          {result.career_match && (
            <div className="text-sm space-y-2" style={{ color: "var(--color-text-secondary)" }}>
              <p>方向：{(result.career_match.roles || []).join("、")}</p>
              <p>行业：{(result.career_match.industries || []).join("、")}</p>
              <p>优势：{(result.career_match.strengths || []).join("、")}</p>
              <p>可补：{(result.career_match.growth_areas || []).join("、")}</p>
            </div>
          )}
          {result.notice && (
            <p className="text-xs mt-3" style={{ color: "var(--color-text-muted)" }}>{result.notice}</p>
          )}
        </div>
      )}
    </div>
  );
}
