import type {
  AuthTokenResponse,
  AuthUser,
  ExtensionSettings,
  RecentEvaluation,
} from "./client.js";

const SETTINGS_KEY = "lanternSettings";
const HISTORY_KEY = "lanternHistory";
const AUTH_SESSION_KEY = "lanternAuthSession";

export interface AuthSession {
  apiBaseUrl: string;
  accessToken: string;
  refreshToken: string;
  expiresAt: number;
  user: AuthUser;
}

function isSettings(value: unknown): value is Partial<ExtensionSettings> {
  if (typeof value !== "object" || value === null) return false;
  const settings = value as Record<string, unknown>;
  return ["apiBaseUrl", "projectId", "apiKey", "modelName", "modelVersion"].every(
    (key) => settings[key] === undefined || typeof settings[key] === "string",
  );
}

export async function loadSettings(): Promise<Partial<ExtensionSettings> | undefined> {
  const sessionValues = await chrome.storage.session.get(SETTINGS_KEY);
  const sessionSettings = sessionValues[SETTINGS_KEY];
  if (isSettings(sessionSettings)) return sessionSettings;

  const legacyValues = await chrome.storage.local.get(SETTINGS_KEY);
  const legacySettings = legacyValues[SETTINGS_KEY];
  if (!isSettings(legacySettings)) return undefined;

  await chrome.storage.session.set({ [SETTINGS_KEY]: legacySettings });
  await chrome.storage.local.remove(SETTINGS_KEY);
  return legacySettings;
}

export async function saveSettings(settings: ExtensionSettings): Promise<void> {
  await chrome.storage.session.set({ [SETTINGS_KEY]: settings });
}

function isAuthSession(value: unknown): value is AuthSession {
  if (typeof value !== "object" || value === null) return false;
  const session = value as Record<string, unknown>;
  const user = session.user;
  return (
    typeof session.accessToken === "string" &&
    typeof session.apiBaseUrl === "string" &&
    typeof session.refreshToken === "string" &&
    typeof session.expiresAt === "number" &&
    typeof user === "object" &&
    user !== null &&
    "id" in user &&
    typeof user.id === "string" &&
    "email" in user &&
    typeof user.email === "string" &&
    "display_name" in user &&
    typeof user.display_name === "string"
  );
}

export async function loadAuthSession(): Promise<AuthSession | undefined> {
  const stored = await chrome.storage.session.get(AUTH_SESSION_KEY);
  return isAuthSession(stored[AUTH_SESSION_KEY])
    ? stored[AUTH_SESSION_KEY]
    : undefined;
}

export async function saveAuthTokens(
  tokens: AuthTokenResponse,
  apiBaseUrl: string,
): Promise<AuthSession> {
  const session: AuthSession = {
    apiBaseUrl,
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
    expiresAt: Date.now() + tokens.expires_in * 1000,
    user: tokens.user,
  };
  await chrome.storage.session.set({ [AUTH_SESSION_KEY]: session });
  return session;
}

export async function clearAuthSession(): Promise<void> {
  await chrome.storage.session.remove(AUTH_SESSION_KEY);
}

export async function loadHistory(): Promise<RecentEvaluation[]> {
  const stored = await chrome.storage.local.get(HISTORY_KEY);
  const history = stored[HISTORY_KEY];
  if (!Array.isArray(history)) return [];
  return history.filter(
    (entry): entry is RecentEvaluation =>
      typeof entry === "object" &&
      entry !== null &&
      typeof entry.runId === "string" &&
      typeof entry.eventId === "string" &&
      typeof entry.status === "string" &&
      typeof entry.completedAt === "string",
  ).slice(0, 10);
}

export async function saveHistoryEntry(entry: RecentEvaluation): Promise<RecentEvaluation[]> {
  const history = [
    entry,
    ...(await loadHistory()).filter((existing) => existing.runId !== entry.runId),
  ].slice(0, 10);
  await chrome.storage.local.set({ [HISTORY_KEY]: history });
  return history;
}

export async function clearHistory(): Promise<void> {
  await chrome.storage.local.remove(HISTORY_KEY);
}
