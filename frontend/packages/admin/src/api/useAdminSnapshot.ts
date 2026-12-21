import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  createAdminApi,
  type AdminFunnelResponse,
  type AdminHealthResponse,
  type AdminNarrativeResponse,
  type AdminStatsResponse,
} from "@looma/shared-core";
import { createAdminApiClient } from "./adminApiClient";

export interface AdminSnapshot {
  stats: AdminStatsResponse | null;
  funnel: AdminFunnelResponse | null;
  narrative: AdminNarrativeResponse | null;
  health: AdminHealthResponse | null;
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return String(error.body?.message || error.body?.error || error.message);
  }
  return error instanceof Error ? error.message : "加载管理数据失败";
}

export function useAdminSnapshot() {
  const api = useMemo(() => createAdminApi(createAdminApiClient()), []);
  const [data, setData] = useState<AdminSnapshot>({
    stats: null,
    funnel: null,
    narrative: null,
    health: null,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [stats, funnel, narrative, health] = await Promise.all([
        api.stats(),
        api.funnel(30),
        api.narrative(),
        api.health(),
      ]);
      setData({ stats, funnel, narrative, health });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => {
    let cancelled = false;
    void refresh().then(() => {
      if (cancelled) return;
    });
    return () => {
      cancelled = true;
    };
  }, [refresh]);

  return { ...data, loading, error, refresh };
}
