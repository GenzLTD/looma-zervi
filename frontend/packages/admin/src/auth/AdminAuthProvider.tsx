import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  createAuthApi,
  isAdmin,
  LOOMA_TOKEN_KEY,
  type UserProfile,
} from "@looma/shared-core";
import { createAdminApiClient, setAdminUnauthorizedHandler } from "../api/adminApiClient";

type AuthStatus = "checking" | "guest" | "ready" | "denied";

interface AdminAuthContextValue {
  token: string | null;
  user: UserProfile | null;
  status: AuthStatus;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AdminAuthContext = createContext<AdminAuthContextValue | null>(null);

/** Local-only shell preview. Never compiled into production builds. */
const SHELL_PREVIEW =
  import.meta.env.DEV && import.meta.env.VITE_ADMIN_SHELL_PREVIEW === "1";

const PREVIEW_EMAIL = import.meta.env.VITE_ADMIN_PREVIEW_EMAIL;
const PREVIEW_PASSWORD = import.meta.env.VITE_ADMIN_PREVIEW_PASSWORD;

export function AdminAuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [status, setStatus] = useState<AuthStatus>("checking");

  const client = useMemo(() => createAdminApiClient(), []);
  const authApi = useMemo(() => createAuthApi(client), [client]);

  const logout = useCallback(() => {
    void client.clearToken();
    setToken(null);
    setUser(null);
    setStatus("guest");
  }, [client]);

  useEffect(() => {
    setAdminUnauthorizedHandler(logout);
    return () => setAdminUnauthorizedHandler(() => undefined);
  }, [logout]);

  useEffect(() => {
    let cancelled = false;

    const restore = async () => {
      if (SHELL_PREVIEW) {
        if (!PREVIEW_EMAIL || !PREVIEW_PASSWORD) {
          setStatus("guest");
          return;
        }

        try {
          // Real local login: preview mode skips the form, not the backend gate.
          const response = await authApi.login({
            email: PREVIEW_EMAIL,
            password: PREVIEW_PASSWORD,
          });
          await client.setToken(response.access_token);
          const profile = await authApi.profile();
          if (cancelled) return;

          if (!isAdmin(profile.role)) {
            await client.clearToken();
            setUser(profile);
            setStatus("denied");
            return;
          }

          setToken(response.access_token);
          setUser(profile);
          setStatus("ready");
        } catch {
          await client.clearToken();
          if (!cancelled) {
            setToken(null);
            setUser(null);
            setStatus("guest");
          }
        }
        return;
      }

      const existing = localStorage.getItem(LOOMA_TOKEN_KEY);
      if (!existing) {
        if (!cancelled) setStatus("guest");
        return;
      }

      if (!cancelled) setStatus("checking");

      try {
        const profile = await authApi.profile();
        if (cancelled) return;

        if (!isAdmin(profile.role)) {
          setUser(profile);
          setStatus("denied");
          return;
        }

        setToken(existing);
        setUser(profile);
        setStatus("ready");
      } catch {
        await client.clearToken();
        if (!cancelled) {
          setToken(null);
          setUser(null);
          setStatus("guest");
        }
      }
    };

    void restore();
    return () => {
      cancelled = true;
    };
  }, [authApi, client]);

  const login = useCallback(
    async (email: string, password: string) => {
      const response = await authApi.login({ email, password });
      await client.setToken(response.access_token);

      const profile = await authApi.profile();
      if (!isAdmin(profile.role)) {
        await client.clearToken();
        setToken(null);
        setUser(profile);
        setStatus("denied");
        throw new Error("这个站点只对管理员开放");
      }

      setToken(response.access_token);
      setUser(profile);
      setStatus("ready");
    },
    [authApi, client]
  );

  const value = useMemo<AdminAuthContextValue>(
    () => ({ token, user, status, login, logout }),
    [token, user, status, login, logout]
  );

  return <AdminAuthContext.Provider value={value}>{children}</AdminAuthContext.Provider>;
}

export function useAdminAuth(): AdminAuthContextValue {
  const ctx = useContext(AdminAuthContext);
  if (!ctx) throw new Error("useAdminAuth must be used inside AdminAuthProvider");
  return ctx;
}
