import {
  getSupabaseAccessToken,
  isSupabaseAuthConfigured,
  refreshAccessToken,
  signOutSupabase,
} from "./supabaseAuth";

const TOKEN_STORAGE_KEY = "human_broker_auth_token";

// Empty base keeps same-origin `/api` (Vite proxy, Caddy). Set VITE_API_BASE_URL
// when the SPA is hosted separately from the API.
const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");


export interface ConversationPerson {
  id: string;
  display_name: string;
  avatar_version?: number;
  agent_handle: string;
  is_synthetic: boolean;
  headline: string;
}

export interface ConversationItem {
  id: string;
  person: ConversationPerson;
  last_message: string;
  last_message_at: string;
  matched_at: string;
  matched_reason: string;
  unread: number;
}

export interface ConversationMessageItem {
  id: string;
  body: string;
  mine: boolean;
  created_at: string;
}

export interface ChatTurnResponse {
  user_message: ChatMessageItem;
  assistant_message: ChatMessageItem;
  profile_summary: ProfileSummary;
  profile_approved: boolean;
  profile_version: number;
}

export interface UserSummary {
  id: string;
  email: string;
  display_name: string;
  agent_name: string;
  agent_handle: string;
  is_demo: boolean;
  email_verified?: boolean;
  needs_age_attestation?: boolean;
  incoming_filter_instruction: string | null;
  profile_approved: boolean;
  profile_version: number;
  headline: string;
  notifications_enabled?: boolean;
  contact_note?: string | null;
  open_to_recruiter_contact?: boolean;
  dating_open?: boolean;
  plan?: string;
  onboarding_goals?: string[];
  onboarding_completed_at?: string | null;
  avatar_version?: number;
  outgoing_count: number;
  incoming_count: number;
  incoming_pending_count: number;
}

/** Public avatar URL. The version makes it cacheable forever; a new upload changes the URL. */
export function avatarUrl(userId: string, version: number): string {
  return `${API_BASE}/api/avatars/${userId}?v=${version}`;
}

/** Downscales to 320px and re-encodes as JPEG so the upload stays well under the API ceiling. */
export async function prepareAvatar(file: File): Promise<Blob> {
  const bitmap = await createImageBitmap(file);
  const size = 320;
  const scale = Math.min(1, size / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Could not read that image");
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("Could not read that image"))),
      "image/jpeg",
      0.85,
    ),
  );
}

export interface DemoUserOption {
  id: string;
  email: string;
  display_name: string;
  agent_name: string;
  agent_handle: string;
  headline: string;
  profile_approved: boolean;
}

export interface ProfileFact {
  id: string;
  category:
    | "skills"
    | "interests"
    | "goals"
    | "personality"
    | "preferences"
    | "looking_for";
  text: string;
  source_message_ids: string[];
  confidence: number;
  status: "active" | "superseded";
  superseded_by?: string | null;
}

export interface ProfileStructuredData {
  interests?: string[];
  skills?: string[];
  goals?: string[];
  personality?: string[];
  preferences?: string[];
  looking_for?: string[];
  /** Canonical city/metro derived from the approved Markdown, used for matching. */
  location?: string;
  /** High-level domain tags (e.g. "systems", "ml_ai", "biotech") derived for matching. */
  domains?: string[];
  /** Append-only fact ledger with provenance and supersession history. */
  facts?: ProfileFact[];
}

export interface ProfileSection {
  title: string;
  items: string[];
}

export interface SharedProfileSummary {
  display_name: string;
  headline: string;
  summary: string;
  sections: ProfileSection[];
  // Discord-style header tags (present on snapshots taken after this shipped).
  gender?: string;
  location?: string;
}

export interface ProfileSummary extends SharedProfileSummary {
  approved: boolean;
  hidden_sections?: string[];
  section_titles?: string[];
  typed?: {
    seniority?: string | null;
    remote_preference?: string | null;
    availability?: string | null;
    comp_expectation?: string | null;
    work_authorization?: string | null;
    years_experience?: number | null;
    primary_role?: string | null;
  } | null;
}

export interface ResumeFacts {
  seniority?: string | null;
  remote_preference?: string | null;
  availability?: string | null;
  comp_expectation?: string | null;
  work_authorization?: string | null;
  years_experience?: number | null;
  primary_role?: string | null;
  skills?: string[];
  location?: string | null;
}

export interface PendingOutreach {
  id: string;
  search_intent: string;
  selected_candidates: Array<{
    recipient_user_id: string;
    is_synthetic?: boolean;
    recipient_name: string;
    recipient_agent_handle: string;
  recipient_avatar_version?: number;
    recipient_headline?: string;
    match_score: number;
    sender_reason: string;
    evidence?: string[];
  }>;
  created_at: string;
}

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  metadata: {
    intent?: string;
    wiki_updated?: boolean;
    wiki_change_summary?: string;
    profile_version?: number;
    requires_profile_approval?: boolean;
    show_goals_checklist?: boolean;
    discovery_quota_exceeded?: boolean;
    pending_outreach_id?: string;
    matched_candidates?: PendingOutreach["selected_candidates"];
    dispatched_requests?: Array<{
      id: string;
      recipient_name: string;
      recipient_agent_handle: string;
      sender_reason: string;
      compatibility_score?: number;
      status: string;
    }>;
    incoming_reordered?: boolean;
    active_filter_instruction?: string | null;
    ranked_preview?: Array<{
      id: string;
      sender_name: string;
      agent_rank: number;
      compatibility_score: number;
      matches_active_filter: boolean;
      agent_custom_note?: string | null;
    }>;
  };
  created_at: string;
}

export interface IntroductionRequestItem {
  id: string;
  sender_id: string;
  recipient_id: string;
  sender_name: string;
  sender_is_synthetic?: boolean;
  recipient_is_synthetic?: boolean;
  sender_agent_handle: string;
  sender_avatar_version?: number;
  recipient_name: string;
  recipient_agent_handle: string;
  recipient_avatar_version?: number;
  // Only the sender sees their own query and the parsed criteria; the recipient gets the
  // sender's agent-written reason instead.
  search_intent?: string;
  search_criteria?: Record<string, unknown>;
  sender_profile_summary: SharedProfileSummary;
  // Short intent labels derived server-side, e.g. ["friends", "work"].
  sender_looking_for?: string[];
  // What the sender was allowed to see about the recipient, captured at dispatch.
  recipient_profile_summary?: SharedProfileSummary;
  sender_reason: string;
  sender_match_score: number;
  // The recipient agent's private assessment. It is never sent to the sender, so every
  // field below is optional: the outgoing view only carries the sender's own data.
  compatibility_score?: number;
  compatibility_explanation?: string;
  compatibility_status?: "provisional" | "evaluated";
  compatibility_breakdown?: {
    shared_interests?: string[];
    complementary_skills?: string[];
    common_goals?: string[];
    preference_alignment?: string;
    intent_relevance?: string;
  };
  agent_rank?: number;
  agent_custom_note?: string | null;
  matches_active_filter?: boolean;
  counterparty_contact?: string | null;
  status: "pending" | "accepted" | "declined";
  responded_at: string | null;
  created_at: string;
}

export function getStoredToken(): string | null {
  // The app JWT persists in localStorage so a sign-in survives closing the browser
  // (72h expiry bounds the window; the Supabase refresh token stays in the httpOnly
  // cookie and is never readable by JS). sessionStorage held the previous build's
  // token and is migrated up once.
  try {
    const persisted = localStorage.getItem(TOKEN_STORAGE_KEY);
    if (persisted) return persisted;
    const legacy = sessionStorage.getItem(TOKEN_STORAGE_KEY);
    if (legacy) {
      localStorage.setItem(TOKEN_STORAGE_KEY, legacy);
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
      return legacy;
    }
  } catch {
    /* storage unavailable */
  }
  return null;
}

const USER_STORAGE_KEY = "human_broker_cached_user";

export function getStoredUser(): UserSummary | null {
  // Cached profile summary so a returning user sees the app shell instantly
  // while boot revalidates the session in the background. Boot always refreshes
  // (and clears on 401), so stale fields never survive a real sign-out.
  try {
    const raw = localStorage.getItem(USER_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as UserSummary;
    return parsed && parsed.id ? parsed : null;
  } catch {
    return null;
  }
}

export function setStoredUser(user: UserSummary | null): void {
  try {
    if (user) {
      localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(user));
    } else {
      localStorage.removeItem(USER_STORAGE_KEY);
    }
  } catch {
    /* storage unavailable */
  }
}

const CHAT_STORAGE_KEY = "human_broker_chat_cache";

export interface StoredChatCache {
  user_id: string;
  messages: ChatMessageItem[];
  profile_summary: ProfileSummary | null;
  profile_approved: boolean;
  pending_outreaches: PendingOutreach[];
}

export function getStoredChatCache(): StoredChatCache | null {
  // Last good chat payload, so a returning user paints real content on first
  // render while boot revalidates in the background. Keyed by user id: App
  // only seeds when it matches the cached user, so accounts never cross.
  try {
    const raw = localStorage.getItem(CHAT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredChatCache;
    return parsed && parsed.user_id && Array.isArray(parsed.messages) ? parsed : null;
  } catch {
    return null;
  }
}

export function setStoredChatCache(userId: string, cache: Omit<StoredChatCache, "user_id">): void {
  try {
    const payload: StoredChatCache = {
      user_id: userId,
      messages: cache.messages.slice(-25),
      profile_summary: cache.profile_summary,
      profile_approved: cache.profile_approved,
      pending_outreaches: cache.pending_outreaches,
    };
    localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    /* storage unavailable or quota exceeded: cache is best-effort */
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      localStorage.removeItem(USER_STORAGE_KEY);
      localStorage.removeItem(CHAT_STORAGE_KEY);
    }
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    /* storage unavailable */
  }
}

async function apiFetch<T>(path: string, init: RequestInit = {}, retried = false): Promise<T> {
  const localToken = getStoredToken();
  const token =
    localToken ?? (isSupabaseAuthConfigured ? await getSupabaseAccessToken() : null);

  const headers = new Headers(init.headers || {});
  if (!headers.has("Content-Type") && init.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}/api${path}`, {
    ...init,
    headers,
    signal: init.signal ?? AbortSignal.timeout(90_000),
  });

  if (res.status === 401 && !localToken && !retried && isSupabaseAuthConfigured) {
    const refreshed = await refreshAccessToken();
    if (refreshed) return apiFetch<T>(path, init, true);
  }

  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    const message =
      payload?.error?.message ||
      payload?.detail ||
      `Request failed (${res.status})`;
    throw Object.assign(new Error(message), { status: res.status });
  }
  if (payload === null || typeof payload !== "object") {
    throw Object.assign(new Error("Unexpected response from the server."), {
      status: 502,
    });
  }
  return payload as T;
}

export interface SavedSearchItem {
  id: string;
  name: string;
  query_text: string;
  intent_kind: string;
  last_result_ids?: string[];
  last_run_at: string | null;
  alerts_enabled: boolean;
  last_alerted_at: string | null;
  created_at: string | null;
}

export const api = {
  getDemoUsers: () => apiFetch<{ demo_users: DemoUserOption[] }>("/auth/demo-users"),

  demoLogin: async (email: string) => {
    const res = await apiFetch<{ token: string; user: UserSummary }>("/auth/demo-login", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
    setStoredToken(res.token);
    return res;
  },

  resetDemo: () =>
    apiFetch<{ status: string }>("/auth/reset-demo", {
      method: "POST",
    }),

  login: async (email: string, password: string) => {
    const res = await apiFetch<{ token: string; user: UserSummary }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setStoredToken(res.token);
    return res;
  },

  signup: async (
    email: string,
    password: string,
    displayName: string,
    age: number,
    acceptTerms: boolean,
  ) => {
    return apiFetch<{ status: string }>("/auth/signup", {
      method: "POST",
      body: JSON.stringify({
        email,
        password,
        display_name: displayName,
        age,
        accept_terms: acceptTerms,
      }),
    });
  },

  resendVerification: () =>
    apiFetch<{ status: string }>("/auth/verify/email", { method: "POST" }),

  confirmEmail: (token: string) =>
    apiFetch<{ status: string }>("/auth/verify/email/confirm", {
      method: "POST",
      body: JSON.stringify({ token }),
    }),

  forgotPassword: (email: string) =>
    apiFetch<{ status: string }>("/auth/password/forgot", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),

  resetPassword: (token: string, password: string) =>
    apiFetch<{ status: string }>("/auth/password/reset", {
      method: "POST",
      body: JSON.stringify({ token, password }),
    }),

  attestAge: (age: number) =>
    apiFetch<{ status: string }>("/auth/age-attestation", {
      method: "POST",
      body: JSON.stringify({ age }),
    }),

  logout: async () => {
    await signOutSupabase();
    setStoredToken(null);
  },

  me: () => apiFetch<{ user: UserSummary }>("/auth/me"),

  getChatState: () =>
    apiFetch<{
      agent: { name: string; handle: string };
      profile_summary: ProfileSummary;
      profile_approved: boolean;
      profile_version: number;
      pending_outreaches: PendingOutreach[];
      messages: ChatMessageItem[];
    }>("/agent/chat"),

  sendChatMessage: (content: string, autoApproveProfile = false) =>
    apiFetch<ChatTurnResponse>("/agent/chat", {
      method: "POST",
      body: JSON.stringify({ content, auto_approve_profile: autoApproveProfile }),
    }),

  // Same turn, but the server narrates its stages over SSE so an eight-second model call is
  // not eight seconds of nothing. Plain-language replies also arrive token by token.
  sendChatMessageStream: async (
    content: string,
    onStage?: (stage: string) => void,
    onToken?: (fragment: string) => void,
    autoApproveProfile = false,
  ): Promise<ChatTurnResponse> => {
    const localToken = getStoredToken();
    const token =
      localToken ?? (isSupabaseAuthConfigured ? await getSupabaseAccessToken() : null);
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;

    const res = await fetch(`${API_BASE}/api/agent/chat/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify({ content, auto_approve_profile: autoApproveProfile }),
      signal: AbortSignal.timeout(120_000),
    });
    if (!res.ok) {
      const payload = await res.json().catch(() => ({}));
      const message =
        payload?.error?.message || payload?.detail || `Request failed (${res.status})`;
      throw new Error(message);
    }
    if (!res.body) throw new Error("Streaming is not available in this browser.");

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let result: ChatTurnResponse | null = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf("\n\n");

        let event = "message";
        let data = "";
        for (const line of frame.split("\n")) {
          if (line.startsWith("event:")) event = line.slice(6).trim();
          else if (line.startsWith("data:")) data += line.slice(5).trim();
        }
        if (!data) continue;
        const parsed = JSON.parse(data);
        if (event === "stage") onStage?.(parsed.stage as string);
        else if (event === "token") onToken?.(parsed.token as string);
        else if (event === "error") throw new Error(parsed.message || "The agent failed.");
        else if (event === "message") result = parsed as ChatTurnResponse;
      }
    }

    if (!result) throw new Error("The agent stopped before answering. Please try again.");
    return result;
  },

  clearChat: () =>
    apiFetch<{ cleared: number }>("/agent/chat", {
      method: "DELETE",
    }),

  approveProfile: (pendingOutreachId?: string, selectedRecipientIds?: string[]) =>
    apiFetch<{
      profile_approved: boolean;
      profile_version: number;
      dispatched_count: number;
      dispatched_requests: Array<{
        id: string;
        recipient_name: string;
        recipient_agent_handle: string;
        sender_reason: string;
        status: string;
      }>;
    }>("/profile/approve", {
      method: "POST",
      body: JSON.stringify({
        pending_outreach_id: pendingOutreachId,
        selected_recipient_ids: selectedRecipientIds,
      }),
    }),

  getOutgoingRequests: (offset = 0, limit = 50) =>
    apiFetch<{
      outgoing_requests: IntroductionRequestItem[];
      pending_outreaches: PendingOutreach[];
      total_count: number;
      new_count: number;
      next_offset: number | null;
    }>(`/requests/outgoing?offset=${offset}&limit=${limit}`),

  getIncomingRequests: (offset = 0, limit = 50) =>
    apiFetch<{
      active_filter_instruction: string | null;
      total_count: number;
      new_count: number;
      next_offset: number | null;
      incoming_requests: IntroductionRequestItem[];
    }>(`/requests/incoming?offset=${offset}&limit=${limit}`),

  markIncomingSeen: () =>
    apiFetch<{ status: string }>("/requests/incoming/seen", { method: "POST" }),

  markOutgoingSeen: () =>
    apiFetch<{ status: string }>("/requests/outgoing/seen", { method: "POST" }),

  respondToRequest: (requestId: string, decision: "accepted" | "declined") =>
    apiFetch<{ request: IntroductionRequestItem }>(`/requests/${requestId}/respond`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    }),

  resetIncomingFilter: () =>
    apiFetch<{ status: string }>("/requests/incoming/reset-filter", {
      method: "POST",
    }),

  getProfile: () => apiFetch<ProfileSummary>("/profile"),

  listSavedSearches: () => apiFetch<SavedSearchItem[]>("/saved-searches"),

  createSavedSearch: (query_text: string, name?: string) =>
    apiFetch<SavedSearchItem>("/saved-searches", {
      method: "POST",
      body: JSON.stringify({ query_text, ...(name ? { name } : {}) }),
    }),

  updateSavedSearch: (
    id: string,
    payload: { name?: string; alerts_enabled?: boolean },
  ) =>
    apiFetch<SavedSearchItem>(`/saved-searches/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteSavedSearch: (id: string) =>
    apiFetch<{ deleted: boolean }>(`/saved-searches/${id}`, { method: "DELETE" }),

  runSavedSearch: (id: string) =>
    apiFetch<{
      candidates: unknown[];
      new_matches: string[];
      profile_incomplete?: boolean;
      quota_exceeded?: boolean;
    }>(`/saved-searches/${id}/run`, { method: "POST" }),

  updateVisibility: (hiddenSections: string[]) =>
    apiFetch<ProfileSummary>("/profile/visibility", {
      method: "PATCH",
      body: JSON.stringify({ hidden_sections: hiddenSections }),
    }),

  previewResumeFile: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<{ facts: ResumeFacts }>("/profile/import-resume-file", {
      method: "POST",
      body: form,
    });
  },

  confirmResumeImport: (facts: ResumeFacts) =>
    apiFetch<ProfileSummary>("/profile/import-resume/confirm", {
      method: "POST",
      body: JSON.stringify(facts),
    }),

  getBillingConfig: () =>
    apiFetch<{
      client_token: string;
      environment: string;
      prices: Record<string, { monthly?: string; annual?: string }>;
      current_plan: string;
    }>("/billing/config"),

  saveOnboardingGoals: (goals: string[]) =>
    apiFetch<{
      onboarding_goals: string[];
      onboarding_completed_at: string | null;
      dating_open: boolean;
    }>("/account/onboarding-goals", {
      method: "PATCH",
      body: JSON.stringify({ goals }),
    }),

  updatePreferences: (payload: {
    notifications_enabled?: boolean;
    contact_note?: string | null;
      open_to_recruiter_contact?: boolean;
    dating_open?: boolean;
  }) =>
    apiFetch<{
      notifications_enabled: boolean;
      contact_note: string | null;
      open_to_recruiter_contact: boolean;
      dating_open: boolean;
    }>("/account", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  whoFoundMe: () =>
    apiFetch<{
      viewers: {
        user_id: string;
        display_name: string;
        agent_handle: string;
        times_found: number;
        last_seen_at: string | null;
      }[];
    }>("/account/who-found-me"),

  uploadAvatar: async (file: File) => {
    const body = await prepareAvatar(file);
    return apiFetch<{ avatar_version: number }>("/account/avatar", {
      method: "POST",
      headers: { "Content-Type": "image/jpeg" },
      body,
    });
  },

  removeAvatar: () =>
    apiFetch<{ avatar_version: number }>("/account/avatar", { method: "DELETE" }),

  deleteAccount: (password?: string) =>
    apiFetch<{ deleted: boolean }>("/account?confirm=DELETE", {
      method: "DELETE",
      ...(password ? { body: JSON.stringify({ password }) } : {}),
    }),

  getConversations: () =>
    apiFetch<{ conversations: ConversationItem[]; unread_total: number }>(
      "/conversations",
    ),

  getConversationMessages: (conversationId: string, after?: string) =>
    apiFetch<{
      conversation_id: string;
      person: ConversationPerson | null;
      messages: ConversationMessageItem[];
    }>(
      `/conversations/${conversationId}/messages${
        after ? `?after=${encodeURIComponent(after)}` : ""
      }`,
    ),

  sendConversationMessage: (conversationId: string, body: string) =>
    apiFetch<{ message: ConversationMessageItem }>(
      `/conversations/${conversationId}/messages`,
      { method: "POST", body: JSON.stringify({ body }) },
    ),

  sendTyping: (conversationId: string, typing: boolean) =>
    apiFetch<{ ok: boolean }>(`/conversations/${conversationId}/typing`, {
      method: "POST",
      body: JSON.stringify({ typing }),
    }).catch(() => null),

  streamConversations: async (
    onMessage: (payload: {
      conversation_id: string;
      message: ConversationMessageItem;
      sender: { id: string; display_name: string };
    }) => void,
    signal: AbortSignal,
    onTyping?: (payload: {
      conversation_id: string;
      typing: boolean;
      sender: { id: string; display_name: string };
    }) => void,
  ) => {
    const localToken = getStoredToken();
    const token =
      localToken ?? (isSupabaseAuthConfigured ? await getSupabaseAccessToken() : null);
    const headers: Record<string, string> = { Accept: "text/event-stream" };
    if (token) headers.Authorization = `Bearer ${token}`;

    const res = await fetch(`${API_BASE}/api/conversations/stream`, { headers, signal });
    if (!res.ok || !res.body) {
      // Throwing lets the caller's backoff actually engage: a silent return
      // reset the reconnect delay and hammered the endpoint every second.
      throw new Error(`conversation stream unavailable (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf("\n\n");
        let event = "message";
        let data = "";
        for (const line of frame.split("\n")) {
          if (line.startsWith("event:")) event = line.slice(6).trim();
          else if (line.startsWith("data:")) data += line.slice(5).trim();
        }
        if (event !== "message" || !data) continue;
        try {
          const parsed = JSON.parse(data);
          if (parsed?.type === "typing") onTyping?.(parsed);
          else onMessage(parsed);
        } catch {
          /* a malformed frame is not worth closing the stream over */
        }
      }
    }
  },

  getBlocks: () =>
    apiFetch<{
      blocks: Array<{
        user_id: string;
        display_name: string;
        agent_handle: string;
        blocked_at: string;
      }>;
    }>("/blocks"),

  blockUser: (userId: string) =>
    apiFetch<{ blocked: string }>(`/blocks/${userId}`, { method: "POST" }),

  unblockUser: (userId: string) =>
    apiFetch<{ unblocked: string }>(`/blocks/${userId}`, { method: "DELETE" }),

  reportUser: (
    subjectUserId: string,
    reason: string,
    details: string,
    messageId?: string,
  ) =>
    apiFetch<{ report_id: string; status: string }>("/reports", {
      method: "POST",
      body: JSON.stringify({
        subject_user_id: subjectUserId,
        reason,
        details,
        message_id: messageId,
      }),
    }),
};
