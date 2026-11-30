// Minimal Supabase OAuth (PKCE) client: no dependency on supabase-js at runtime.
// We only need Google sign-in, a token exchange, and refresh.

const BASE_URL = (import.meta.env.VITE_SUPABASE_URL ?? "").replace(/\/+$/, "");
const ANON_KEY = import.meta.env.VITE_SUPABASE_ANON_KEY ?? "";
const SESSION_KEY = "hb_supabase_session";
const VERIFIER_KEY = "hb_pkce_verifier";

export const isSupabaseAuthConfigured = Boolean(BASE_URL && ANON_KEY);

interface StoredSession {
  access_token: string;
  refresh_token: string;
  expires_at: number;
}

function readSession(): StoredSession | null {
  try {
    const raw = localStorage.getItem(SESSION_KEY);
    return raw ? (JSON.parse(raw) as StoredSession) : null;
  } catch {
    return null;
  }
}

function writeSession(session: StoredSession): void {
  localStorage.setItem(SESSION_KEY, JSON.stringify(session));
}

export function clearSupabaseSession(): void {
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
  writeSession({
    access_token: data.access_token,
    refresh_token: data.refresh_token,
    expires_at: Date.now() + (data.expires_in ?? 3600) * 1000,
  });
  sessionStorage.removeItem(VERIFIER_KEY);
  return data.access_token as string;
}

export async function refreshAccessToken(): Promise<string | null> {
  const session = readSession();
  if (!session?.refresh_token) return null;
  const response = await fetch(`${BASE_URL}/auth/v1/token?grant_type=refresh_token`, {
    method: "POST",
    headers: { "content-type": "application/json", apikey: ANON_KEY },
    body: JSON.stringify({ refresh_token: session.refresh_token }),
  }).catch(() => null);
  if (!response || !response.ok) {
    clearSupabaseSession();
    return null;
  }
  const data = await response.json();
  writeSession({
    access_token: data.access_token,
    refresh_token: data.refresh_token ?? session.refresh_token,
    expires_at: Date.now() + (data.expires_in ?? 3600) * 1000,
  });
  return data.access_token as string;
}

export async function getSupabaseAccessToken(): Promise<string | null> {
  const session = readSession();
  if (!session) return null;
  if (session.expires_at > Date.now() + 30_000) return session.access_token;
  return refreshAccessToken();
}

export async function signOutSupabase(): Promise<void> {
  const session = readSession();
  clearSupabaseSession();
  if (!session) return;
  await fetch(`${BASE_URL}/auth/v1/logout`, {
    method: "POST",
    headers: { apikey: ANON_KEY, authorization: `Bearer ${session.access_token}` },
  }).catch(() => undefined);
}
