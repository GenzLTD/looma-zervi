/**
 * 对话记忆 — Navigator 在会话间记住域选择与关键决策。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { createComplianceApi } from "@looma/shared-core";
import { createSaasApiClient } from "../../api/saasApiClient";
import { useConsent } from "../../compliance/useConsent";

const DOMAINS = ["职业域", "身份域", "诗域", "信任域", "自我域", "迷雾域"];

interface MemoryItem {
  domain?: string;
  choice?: string;
  level?: string;
}

interface EngineState {
  visited_domains?: string[];
  memory?: {
    recent?: MemoryItem[];
    deep_count?: number;
    surface_count?: number;
  };
}

const LEVEL_LABEL: Record<string, string> = {
  deep: "跨会话",
  surface: "本次",
  fragment: "碎片",
};

export default function NavigatorMemory() {
  const api = useMemo(() => createSaasApiClient(), []);
  const complianceApi = useMemo(() => createComplianceApi(api), [api]);
  const { ensureConsent, consentPrompt } = useConsent(() => api);
  const [granted, setGranted] = useState(false);
  const [domain, setDomain] = useState("职业域");
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [state, setState] = useState<EngineState | null>(null);

  const loadState = useCallback(async () => {
    const data = await api.get<EngineState>("/v1/narrative/engine/state");
    setState(data);
  }, [api]);

  useEffect(() => {
    void complianceApi.status().then((res) => {
      const ok = Boolean(res.status.navigator_memory);
      setGranted(ok);
      if (ok) void loadState().catch(() => setError("暂时读不到已记住的选择"));
    }).catch(() => setGranted(false));
  }, [complianceApi, loadState]);

  const save = async () => {
    const decision = choice.trim();
    if (!decision || busy) return;
    setBusy(true);
    setError(null);
    try {
      const allowed = await ensureConsent("navigator_memory");
      if (!allowed) {
        setError("未授权时不会记住这次选择。");
        setGranted(false);
        return;
      }
      setGranted(true);
      const started = await api.post<{ session_id: string }>("/v1/narrative/start", { domain });
      await api.post("/v1/narrative/engine/domain-enter", {
        session_id: started.session_id,
        domain,
      });
      await api.post("/v1/narrative/engine/choice", {
        session_id: started.session_id,
        domain,
        choice: decision,
        importance: 3,
      });
      setChoice("");
      await loadState();
    } catch (err) {
      setError(err instanceof Error ? err.message : "没有记住这次选择");
    } finally {
      setBusy(false);
    }
  };

  const recent = (state?.memory?.recent || []).filter((item, index, rows) => {
    const key = `${item.domain || ""}::${item.choice || ""}`;
    return rows.findIndex((row) => `${row.domain || ""}::${row.choice || ""}` === key) === index;
  });

  return (
    <div className="max-w-3xl mx-auto">
      {consentPrompt}
      <h1 className="text-2xl font-bold mb-2" style={{ color: "var(--color-text-primary)" }}>
        对话记忆持久化
      </h1>
      <p className="text-sm mb-6" style={{ color: "var(--color-text-muted)" }}>
        允许 Navigator 在会话间记住您的域选择与关键决策，以延续叙事体验。当前：{granted ? "已授权" : "未授权"}。
      </p>

      <div
        className="rounded-lg p-4 mb-4"
        style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
      >
        <p className="text-xs mb-2" style={{ color: "var(--color-text-muted)" }}>选择一个域</p>
        <div className="flex flex-wrap gap-2 mb-3">
          {DOMAINS.map((item) => {
            const on = item === domain;
            return (
              <button
                key={item}
                type="button"
                onClick={() => setDomain(item)}
                className="text-xs px-3 py-1.5 rounded border cursor-pointer"
                style={{
                  borderColor: on ? "var(--color-primary)" : "#e0e0e0",
                  backgroundColor: on ? "var(--color-primary)" : "transparent",
                  color: on ? "#fff" : "var(--color-text-secondary)",
                }}
              >
                {item}
              </button>
            );
          })}
        </div>
        <textarea
          value={choice}
          onChange={(e) => setChoice(e.target.value)}
          rows={3}
          placeholder="写下这一次的关键决定，例如：先补软件实施经验，再投实施岗。"
          className="w-full text-sm rounded border p-3"
          style={{ borderColor: "#e0e0e0", backgroundColor: "var(--color-bg-surface)" }}
        />
        <div className="flex justify-end mt-3">
          <button
            type="button"
            onClick={() => void save()}
            disabled={busy || !choice.trim()}
            className="text-sm px-4 py-2 rounded text-white border-none cursor-pointer disabled:opacity-50"
            style={{ backgroundColor: "var(--color-primary)" }}
          >
            {busy ? "记住中…" : granted ? "记住这次选择" : "授权并记住"}
          </button>
        </div>
      </div>

      {error && (
        <p className="text-sm mb-4" style={{ color: "var(--color-danger)" }}>{error}</p>
      )}

      <div
        className="rounded-lg p-4"
        style={{ backgroundColor: "var(--color-bg-card)", boxShadow: "var(--shadow-sm)" }}
      >
        <p className="text-sm font-medium mb-3" style={{ color: "var(--color-text-primary)" }}>
          已记住的选择
        </p>
        {recent.length === 0 ? (
          <p className="text-xs" style={{ color: "var(--color-text-muted)" }}>
            还没有跨会话记忆。授权后写下一次关键决定，刷新页面仍然在。
          </p>
        ) : (
          <ul className="space-y-2">
            {recent.map((item, index) => (
              <li key={`${item.domain}-${item.choice}-${index}`} className="text-sm">
                <span style={{ color: "var(--color-primary)" }}>{item.domain || "未分域"}</span>
                <span style={{ color: "var(--color-text-muted)" }}>
                  {" · "}{LEVEL_LABEL[item.level || ""] || item.level}
                </span>
                <p style={{ color: "var(--color-text-secondary)" }}>{item.choice}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
