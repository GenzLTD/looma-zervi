/** 管理台域名。这些主机只接待管理员，不给普通访客使用。 */
const ADMIN_CONSOLE_HOSTS = new Set([
  "tspace.genz.ltd",
  "tspace.szbolent.com",
]);

export function isAdminConsoleHost(): boolean {
  if (typeof window === "undefined") return false;
  return ADMIN_CONSOLE_HOSTS.has(window.location.hostname);
}
