const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export async function requestBackendPermission(baseUrl: string): Promise<boolean> {
  const parsed = new URL(baseUrl);
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("Backend URL must use HTTP or HTTPS.");
  }
  if (parsed.username || parsed.password) {
    throw new Error("Backend URL must not contain embedded credentials.");
  }
  if (parsed.protocol === "http:" && !LOCAL_HOSTS.has(parsed.hostname)) {
    throw new Error("HTTPS is required except for localhost development.");
  }
  if (parsed.protocol === "http:") return true;

  return chrome.permissions.request({
    origins: [`${parsed.origin}/*`],
  });
}
