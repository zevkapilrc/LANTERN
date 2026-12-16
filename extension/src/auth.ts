import {
  apiUrl,
  exchangeAuthorizationCode,
  LanternApiError,
  refreshAuthorizationToken,
  type AuthTokenResponse,
  type ExtensionSettings,
} from "./client.js";
import {
  clearAuthSession,
  loadAuthSession,
  saveAuthTokens,
  type AuthSession,
} from "./storage.js";
import { requestBackendPermission } from "./permissions.js";

const CLIENT_ID = "lantern-browser-extension";

function base64Url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function randomToken(byteLength: number): string {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return base64Url(bytes);
}

async function exchange(
  baseUrl: string,
  code: string,
  codeVerifier: string,
  redirectUri: string,
): Promise<AuthTokenResponse> {
  return exchangeAuthorizationCode(baseUrl, { code, codeVerifier, redirectUri });
}

export async function signIn(settings: ExtensionSettings): Promise<AuthSession> {
  if (!(await requestBackendPermission(settings.apiBaseUrl))) {
    throw new Error("Permission to connect to the LANTERN backend was not granted.");
  }
  const redirectUri = chrome.identity.getRedirectURL();
  const verifier = randomToken(64);
  const challenge = base64Url(
    new Uint8Array(
      await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)),
    ),
  );
  const state = randomToken(32);
  const authorizationUrl = new URL(apiUrl(settings.apiBaseUrl, "/api/v1/auth/authorize"));
  authorizationUrl.search = new URLSearchParams({
    client_id: CLIENT_ID,
    redirect_uri: redirectUri,
    response_type: "code",
    code_challenge: challenge,
    code_challenge_method: "S256",
    state,
  }).toString();

  const redirectedTo = await chrome.identity.launchWebAuthFlow({
    url: authorizationUrl.toString(),
    interactive: true,
  });
  if (!redirectedTo) throw new Error("LANTERN sign-in was cancelled.");
  const callback = new URL(redirectedTo);
  const expected = new URL(redirectUri);
  const code = callback.searchParams.get("code");
  if (
    callback.origin !== expected.origin ||
    callback.pathname !== expected.pathname ||
    callback.searchParams.get("state") !== state ||
    !code
  ) {
    throw new Error("The LANTERN sign-in callback did not match this request.");
  }
  return saveAuthTokens(
    await exchange(settings.apiBaseUrl, code, verifier, redirectUri),
    apiUrl(settings.apiBaseUrl, "").replace(/\/+$/, ""),
  );
}

export async function activeAuthSession(
  baseUrl: string,
): Promise<AuthSession | undefined> {
  const session = await loadAuthSession();
  if (!session) return undefined;
  const normalizedBaseUrl = apiUrl(baseUrl, "").replace(/\/+$/, "");
  if (session.apiBaseUrl !== normalizedBaseUrl) {
    await clearAuthSession();
    throw new Error("The configured backend changed. Sign in to that LANTERN server again.");
  }
  if (session.expiresAt > Date.now() + 30_000) return session;

  try {
    return await saveAuthTokens(
      await refreshAuthorizationToken(baseUrl, session.refreshToken),
      normalizedBaseUrl,
    );
  } catch (error) {
    if (
      error instanceof LanternApiError &&
      (error.statusCode === 401 || error.statusCode === 403)
    ) {
      await clearAuthSession();
      throw new Error("Your LANTERN sign-in expired. Sign in again.");
    }
    throw error;
  }
}

export async function signOut(settings: ExtensionSettings): Promise<void> {
  const session = await activeAuthSession(settings.apiBaseUrl);
  if (!session) return;
  const response = await fetch(apiUrl(settings.apiBaseUrl, "/api/v1/auth/logout"), {
    method: "POST",
    headers: { Authorization: `Bearer ${session.accessToken}` },
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) {
    throw new LanternApiError(
      `Sign-out could not be confirmed (${response.status}).`,
      response.status,
      "logout_failed",
    );
  }
  await clearAuthSession();
}
