import { createApiClient, LOOMA_TOKEN_KEY, type ApiClient } from "@looma/shared-core";

type UnauthorizedHandler = () => void;

let unauthorizedHandler: UnauthorizedHandler = () => undefined;

/** AdminAuthProvider registers a single logout handler at app bootstrap. */
export function setAdminUnauthorizedHandler(handler: UnauthorizedHandler): void {
  unauthorizedHandler = handler;
}

/**
 * Standalone admin API client.
 *
 * It deliberately does not import the SaaS auth store: the admin console is a
 * separate product surface and shares only the Looma JWT key / API contract.
 */
export function createAdminApiClient(
  overrides?: Partial<Parameters<typeof createApiClient>[0]>,
): ApiClient {
  const baseURL = import.meta.env.VITE_API_BASE ?? "";

  return createApiClient({
    baseURL,
    tokenKey: LOOMA_TOKEN_KEY,
    onUnauthorized: () => unauthorizedHandler(),
    ...overrides,
  });
}
