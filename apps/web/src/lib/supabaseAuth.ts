// Minimal Supabase OAuth (PKCE) client: no dependency on supabase-js at runtime.
// We only need Google sign-in, a token exchange, and refresh.
//
// Session shape: the short-lived access token lives in memory only. The refresh token
// is handed to the API, which stores it in an httpOnly cookie and refreshes server-side
// (see POST /api/auth/session + /api/auth/refresh) — JS never persists a long-lived
// credential that any future XSS could exfiltrate.

const BASE_URL = (import.meta.env.VITE_SUPABASE_URL ?? "").replace(/\/+$/, "");
const ANON_KEY = import.meta.env.VITE_SUPABASE_ANON_KEY ?? "";
const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const SESSION_KEY = "hb_supabase_session"; // legacy localStorage session (migrated once)
const VERIFIER_KEY = "hb_pkce_verifier";

export const isSupabaseAuthConfigured = Boolean(BASE_URL && ANON_KEY);

let memoryAccess: { token: string; expiresAt: number } | null = null;
let refreshInFlight: Promise<string | null> | null = null;

export function clearSupabaseSession(): void {
  memoryAccess = null;
  localStorage.removeItem(SESSION_KEY);
  sessionStorage.removeItem(VERIFIER_KEY);
}

function base64Url(bytes: ArrayBuffer): string {
  const view = new Uint8Array(bytes);
  return btoa(String.fromCharCode(...view))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

async function postToApiSession(path: string, body?: unknown): Promise<Response | null> {
  try {
    return await fetch(`${API_BASE}/api/auth${path}`, {
      method: "POST",
      credentials: "include",
      headers: body ? { "content-type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    return null;
  }
}

async function handTokensToApi(accessToken: string, refreshToken: string): Promise<void> {
  memoryAccess = {
    token: accessToken,
    expiresAt: Date.now() + 55 * 60 * 1000,
  };
  localStorage.removeItem(SESSION_KEY);
  await postToApiSession("/session", {
    access_token: accessToken,
    refresh_token: refreshToken,
  });
}

// One-time migration: a previous build persisted the whole session in localStorage.
// Move it into the httpOnly cookie and erase the local copy.
async function migrateLegacySession(): Promise<void> {
  let raw: string | null = null;
  try {
    raw = localStorage.getItem(SESSION_KEY);
  } catch {
    return;
  }
  if (!raw) return;
  localStorage.removeItem(SESSION_KEY);
  try {
    const session = JSON.parse(raw) as {
      access_token?: string;
      refresh_token?: string;
      expires_at?: number;
    };
    if (!session.access_token || !session.refresh_token) return;
    memoryAccess = {
      token: session.access_token,
      expiresAt: session.expires_at ?? Date.now(),
    };
    await postToApiSession("/session", {
      access_token: session.access_token,
      refresh_token: session.refresh_token,
    });
  } catch {
    // Corrupt legacy entry: dropped above; the next refresh/sign-in re-establishes.
  }
}

export async function beginGoogleSignIn(): Promise<void> {
  if (!isSupabaseAuthConfigured) throw new Error("Google sign-in is not configured.");
  const verifier = base64Url(crypto.getRandomValues(new Uint8Array(32)).buffer);
  sessionStorage.setItem(VERIFIER_KEY, verifier);
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  const params = new URLSearchParams({
    provider: "google",
    redirect_to: window.location.origin,
    code_challenge: base64Url(digest),
    code_challenge_method: "s256",
  });
  window.location.assign(`${BASE_URL}/auth/v1/authorize?${params.toString()}`);
}

export async function consumeAuthCallback(): Promise<string | null> {
  const url = new URL(window.location.href);
  const error = url.searchParams.get("error_description") ?? url.searchParams.get("error");
  const code = url.searchParams.get("code");
  if (!error && !code) return null;

  url.searchParams.delete("error");
  url.searchParams.delete("error_description");
  url.searchParams.delete("code");
  url.searchParams.delete("state");
  window.history.replaceState({}, "", url.pathname + url.search + url.hash);

  if (error) throw new Error(decodeURIComponent(error));
  const verifier = sessionStorage.getItem(VERIFIER_KEY);
  if (!verifier) throw new Error("Sign-in expired. Please try again.");

  const response = await fetch(`${BASE_URL}/auth/v1/token?grant_type=pkce`, {
    method: "POST",
    headers: { "content-type": "application/json", apikey: ANON_KEY },
    body: JSON.stringify({ auth_code: code, code_verifier: verifier }),
  });
  if (!response.ok) throw new Error(`Sign-in failed (${response.status}). Please try again.`);

  const data = await response.json();
  sessionStorage.removeItem(VERIFIER_KEY);
  await handTokensToApi(data.access_token as string, data.refresh_token as string);
  if (typeof data.expires_in === "number") {
    memoryAccess = {
      token: data.access_token as string,
      expiresAt: Date.now() + (data.expires_in as number) * 1000,
    };
  }
  return data.access_token as string;
}

export function refreshAccessToken(): Promise<string | null> {
  // Single-flight: concurrent callers near expiry share one refresh. The refresh token
  // rotates on every use, so racing refreshes used to invalidate the fresh session.
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const response = await postToApiSession("/refresh");
      if (!response || !response.ok) {
        memoryAccess = null;
        return null;
      }
      const data = await response.json().catch(() => null);
      const token = (data as { access_token?: string } | null)?.access_token;
      if (!token) {
        memoryAccess = null;
        return null;
      }
      memoryAccess = {
        token,
        expiresAt: Date.now() + (((data as { expires_in?: number }).expires_in ?? 3600) * 1000),
      };
      return token;
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

export async function getSupabaseAccessToken(): Promise<string | null> {
  if (!memoryAccess) await migrateLegacySession();
  if (memoryAccess && memoryAccess.expiresAt > Date.now() + 30_000) {
    return memoryAccess.token;
  }
  return refreshAccessToken();
}

export async function signOutSupabase(): Promise<void> {
  const token = memoryAccess?.token;
  clearSupabaseSession();
  await postToApiSession("/session/clear");
  if (!token) return;
  await fetch(`${BASE_URL}/auth/v1/logout`, {
    method: "POST",
    headers: { apikey: ANON_KEY, authorization: `Bearer ${token}` },
  }).catch(() => undefined);
}
