import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDownLeft,
  ArrowUpRight,
  MessageCircle,
  MessageSquare,
  Moon,
  Settings2,
  Sun,
  Terminal,
  Users,
} from "lucide-react";
import {
  api,
  getStoredChatCache,
  getStoredToken,
  getStoredUser,
  setStoredChatCache,
  setStoredUser,
  type ChatMessageItem,
  type ConversationItem,
  type DemoUserOption,
  type IntroductionRequestItem,
  type PendingOutreach,
  type ProfileSummary,
  type UserSummary,
} from "@/lib/api";
import {
  consumeAuthCallback,
  getSupabaseAccessToken,
  isSupabaseAuthConfigured,
} from "@/lib/supabaseAuth";
import { Avatar } from "@/components/Avatar";
import { AccountMenu } from "@/components/AccountMenu";
import { AgentChatSection } from "@/components/AgentChatSection";

// Non-chat surfaces load on demand: the initial bundle carries only the shell
// and agent chat (the LCP path). Everything below splits out.
const AuthGate = lazy(() =>
  import("@/components/AuthGate").then((m) => ({ default: m.AuthGate })),
);

// Returning users paint instantly from the last cached chat payload; the
// workspace load that follows replaces it with fresh server state.
const CHAT_SEED = (() => {
  const cachedUser = getStoredUser();
  if (!cachedUser) return null;
  const cache = getStoredChatCache();
  return cache && cache.user_id === cachedUser.id ? cache : null;
})();
const CHAT_SEED_IDS = new Set(CHAT_SEED?.messages.map((m) => m.id) ?? []);
const AccountPage = lazy(() =>
  import("@/components/AccountPage").then((m) => ({ default: m.AccountPage })),
);
const IncomingRequestsSection = lazy(() =>
  import("@/components/IncomingRequestsSection").then((m) => ({
    default: m.IncomingRequestsSection,
  })),
);
const MessagesSection = lazy(() =>
  import("@/components/MessagesSection").then((m) => ({ default: m.MessagesSection })),
);
const PrivacyPage = lazy(() =>
  import("@/components/LegalPages").then((m) => ({ default: m.PrivacyPage })),
);
const RefundPage = lazy(() =>
  import("@/components/LegalPages").then((m) => ({ default: m.RefundPage })),
);
const TermsPage = lazy(() =>
  import("@/components/LegalPages").then((m) => ({ default: m.TermsPage })),
);
const PricingPage = lazy(() =>
  import("@/components/PricingPage").then((m) => ({ default: m.PricingPage })),
);
const WelcomePage = lazy(() =>
  import("@/components/PricingPage").then((m) => ({ default: m.WelcomePage })),
);
const AboutPage = lazy(() =>
  import("@/components/AboutPage").then((m) => ({ default: m.AboutPage })),
);
const AgeAttestationDialog = lazy(() =>
  import("@/components/SecurityDialogs").then((m) => ({ default: m.AgeAttestationDialog })),
);
const ResetPasswordDialog = lazy(() =>
  import("@/components/SecurityDialogs").then((m) => ({ default: m.ResetPasswordDialog })),
);
const OutgoingRequestsSection = lazy(() =>
  import("@/components/OutgoingRequestsSection").then((m) => ({
    default: m.OutgoingRequestsSection,
  })),
);
const AboutYouModal = lazy(() =>
  import("@/components/AboutYouModal").then((m) => ({ default: m.AboutYouModal })),
);
const ReportDialog = lazy(() =>
  import("@/components/ReportDialog").then((m) => ({ default: m.ReportDialog })),
);
import { Button } from "@/components/ui/button";

type SectionTab = "chat" | "messages" | "outgoing" | "incoming" | "account";

function NavButton({
  active,
  label,
  icon,
  badge,
  dot,
  onClick,
}: {
  active: boolean;
  label: string;
  icon: React.ReactNode;
  badge?: number;
  dot?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors ${
        active
          ? "bg-stone-200/70 font-medium text-stone-900 dark:bg-stone-200/20"
          : "text-stone-600 hover:bg-stone-200/40 hover:text-stone-900 dark:hover:bg-stone-200/10"
      }`}
    >
      {icon}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {dot && (
        <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-rose-500" />
      )}
      {badge != null && badge > 0 && (
        <span className="rounded-full bg-stone-900 px-1.5 py-0.5 font-mono text-[10px] leading-none text-stone-50">
          {badge}
        </span>
      )}
    </button>
  );
}

function IconNavButton({
  active,
  label,
  icon,
  badge,
  onClick,
}: {
  active: boolean;
  label: string;
  icon: React.ReactNode;
  badge?: number;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      aria-current={active ? "page" : undefined}
      className={`relative flex h-8 w-8 items-center justify-center rounded-lg transition-colors ${
        active
          ? "bg-stone-200/80 text-stone-900"
          : "text-stone-500 hover:bg-stone-100 hover:text-stone-900"
      }`}
    >
      {icon}
      {badge != null && badge > 0 && (
        <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-stone-900 px-1 font-mono text-[9px] leading-none text-stone-50">
          {badge}
        </span>
      )}
    </button>
  );
}

function MobileTab({
  active,
  label,
  icon,
  badge,
  onClick,
}: {
  active: boolean;
  label: string;
  icon: React.ReactNode;
  badge?: number;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={`relative flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-lg px-1 py-1 text-[10px] leading-none transition-colors ${
        active
          ? "font-medium text-stone-900"
          : "text-stone-500 active:bg-stone-100"
      }`}
    >
      {icon}
      <span className="max-w-full truncate">{label}</span>
      {badge != null && badge > 0 && (
        <span className="absolute right-1 top-0 flex h-4 min-w-4 items-center justify-center rounded-full bg-stone-900 px-1 font-mono text-[9px] text-stone-50">
          {badge}
        </span>
      )}
    </button>
  );
}

export function App() {
  const path = typeof window !== "undefined" ? window.location.pathname : "/";
  const page =
    typeof window !== "undefined"
      ? new URLSearchParams(window.location.search).get("page")
      : null;
  if (path === "/terms" || page === "terms") {
    document.title = "Terms of Service — NameOne";
    return (
      <Suspense fallback={null}>
        <TermsPage />
      </Suspense>
    );
  }
  if (path === "/privacy" || page === "privacy") {
    document.title = "Privacy Policy — NameOne";
    return (
      <Suspense fallback={null}>
        <PrivacyPage />
      </Suspense>
    );
  }
  if (path === "/refund" || page === "refund") {
    document.title = "Refund & Cancellation Policy — NameOne";
    return (
      <Suspense fallback={null}>
        <RefundPage />
      </Suspense>
    );
  }
  if (path === "/about") {
    document.title = "About — NameOne";
    return (
      <Suspense fallback={null}>
        <AboutPage />
      </Suspense>
    );
  }
  if (path === "/pricing" || path === "/checkout") {
    document.title = "Pricing — NameOne";
    return (
      <Suspense fallback={null}>
        <PricingPage />
      </Suspense>
    );
  }
  if (path === "/welcome") {
    document.title = "Welcome — NameOne";
    return (
      <Suspense fallback={null}>
        <WelcomePage />
      </Suspense>
    );
  }

  // Seed from the cached summary so returning users get the shell instantly;
  // boot revalidates with api.me() and clears the cache on 401.
  const [user, setUser] = useState<UserSummary | null>(() => getStoredUser());
  const [demoUsers, setDemoUsers] = useState<DemoUserOption[]>([]);
  const [initializing, setInitializing] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<SectionTab>("chat");
  const [accountOpen, setAccountOpen] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState<number>(() => {
    try {
      const saved = Number(localStorage.getItem("hb-sidebar-width"));
      return saved >= 56 && saved <= 384 ? saved : 256;
    } catch {
      return 256;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem("hb-sidebar-width", String(sidebarWidth));
    } catch {
      /* private mode */
    }
  }, [sidebarWidth]);
  const sidebarCollapsed = sidebarWidth < 96;
  const startSidebarDrag = (e: React.PointerEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = sidebarWidth;
    const move = (ev: PointerEvent) => {
      setSidebarWidth(Math.min(384, Math.max(56, startW + ev.clientX - startX)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      document.body.style.cursor = "";
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    document.body.style.cursor = "col-resize";
  };
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    typeof document !== "undefined" &&
    document.documentElement.classList.contains("dark")
      ? "dark"
      : "light",
  );

  // The inline script in index.html already applied the stored choice; this keeps React in
  // sync when the toggle changes it and remembers the choice for the next visit.
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      localStorage.setItem("hb-theme", theme);
    } catch {
      /* private mode: the class still applies for this page */
    }
  }, [theme]);

  useEffect(() => {
    if (!accountOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setAccountOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [accountOpen]);

  // On a phone the keyboard shrinks the visual viewport but not the layout viewport, so a
  // `100dvh` shell keeps its old height and the composer ends up underneath the keyboard.
  // Track the visual viewport and size the shell from it instead.
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const root = document.documentElement;
    const apply = () => {
      root.style.setProperty("--app-height", `${Math.round(viewport.height)}px`);
      root.style.setProperty("--app-top", `${Math.round(viewport.offsetTop)}px`);
    };
    apply();
    viewport.addEventListener("resize", apply);
    viewport.addEventListener("scroll", apply);
    return () => {
      viewport.removeEventListener("resize", apply);
      viewport.removeEventListener("scroll", apply);
      root.style.removeProperty("--app-height");
      root.style.removeProperty("--app-top");
    };
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const reset = params.get("reset");
    const verify = params.get("verify");
    if (!reset && !verify) return;
    window.history.replaceState({}, "", window.location.pathname);
    if (reset) {
      setResetToken(reset);
      return;
    }
    if (verify) {
      api
        .confirmEmail(verify)
        .then(() => setVerifyNotice("Email confirmed."))
        .catch(() => setVerifyNotice("That confirmation link is invalid or expired."));
    }
  }, []);

  // Desktop always opens on the conversation; a phone resumes the tab the human left.
  const userId = user?.id;
  useEffect(() => {
    if (!userId) return;
    if (window.matchMedia("(min-width: 768px)").matches) {
      setActiveTab("chat");
      return;
    }
    try {
      const saved = localStorage.getItem("hb-tab");
      if (
        saved === "chat" ||
        saved === "messages" ||
        saved === "incoming" ||
        saved === "outgoing" ||
        saved === "account"
      ) {
        setActiveTab(saved);
      }
    } catch {
      /* private mode: nothing to restore */
    }
  }, [userId]);

  useEffect(() => {
    // Not before the account is known: the logged-out mount would overwrite the tab
    // the phone is about to restore.
    if (!userId) return;
    try {
      localStorage.setItem("hb-tab", activeTab);
    } catch {
      /* private mode */
    }
  }, [activeTab, userId]);

  // Agent Chat & profile-summary state (seeded from the chat cache when present)
  const [profileSummary, setProfileSummary] = useState<ProfileSummary | null>(
    CHAT_SEED?.profile_summary ?? null,
  );
  const [profileApproved, setProfileApproved] = useState(
    CHAT_SEED?.profile_approved ?? false,
  );
  const [messages, setMessages] = useState<ChatMessageItem[]>(
    CHAT_SEED?.messages ?? [],
  );
  const [chatLoaded, setChatLoaded] = useState(CHAT_SEED != null);
  // Every server message id seen this session. A persisted copy of an optimistic message is
  // by definition one we have never seen; older identical messages are not.
  const seenMessageIds = useRef<Set<string>>(new Set(CHAT_SEED_IDS));
  const [pendingOutreaches, setPendingOutreaches] = useState<PendingOutreach[]>(
    CHAT_SEED?.pending_outreaches ?? [],
  );
  const [sendingChat, setSendingChat] = useState(false);
  const [chatStage, setChatStage] = useState<string | null>(null);
  const [streamingText, setStreamingText] = useState("");
  const [resetToken, setResetToken] = useState<string | null>(null);
  const [verifyNotice, setVerifyNotice] = useState<string | null>(null);

  // Human-to-human threads
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [liveMessage, setLiveMessage] = useState<{
    conversation_id: string;
    message: { id: string; body: string; mine: boolean; created_at: string };
    sender: { id: string; display_name: string };
  } | null>(null);
  const [typingEvent, setTypingEvent] = useState<{
    conversation_id: string;
    typing: boolean;
    sender: { id: string; display_name: string };
    at: number;
  } | null>(null);

  // Requests state
  const [outgoingRequests, setOutgoingRequests] = useState<
    IntroductionRequestItem[]
  >([]);
  const [incomingRequests, setIncomingRequests] = useState<
    IntroductionRequestItem[]
  >([]);
  const [incomingNextOffset, setIncomingNextOffset] = useState<number | null>(
    null,
  );
  const [outgoingNextOffset, setOutgoingNextOffset] = useState<number | null>(
    null,
  );
  const [outgoingTotal, setOutgoingTotal] = useState(0);
  const [incomingTotal, setIncomingTotal] = useState(0);
  const [newIncoming, setNewIncoming] = useState(0);
  const [newOutgoing, setNewOutgoing] = useState(0);
  const [loadingMoreIncoming, setLoadingMoreIncoming] = useState(false);
  const [loadingMoreOutgoing, setLoadingMoreOutgoing] = useState(false);
  const [reportTarget, setReportTarget] = useState<{
    userId: string;
    displayName: string;
    messageId?: string;
  } | null>(null);
  const [loadingRequests, setLoadingRequests] = useState(false);

  // "What your agent knows" modal + account modal
  const [aboutOpen, setAboutOpen] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  useEffect(() => {
    if (user) setStoredUser(user);
  }, [user]);

  // Generation guard: overlapping loads (boot, poll, post-action refresh) must not let a
  // slower earlier response overwrite fresher state.
  const loadGen = useRef(0);
  const loadWorkspaceData = useCallback(async () => {
    const gen = ++loadGen.current;
    setLoadingRequests(true);
    setErrorBanner(null);
    try {
      // Start everything at once, but paint chat as soon as chat state lands —
      // the slower request lists must not hold the hero/message surface hostage.
      const chatP = api.getChatState();
      const restP = Promise.all([
        api.getOutgoingRequests(),
        api.getIncomingRequests(),
        api.getConversations(),
      ]);
      const chatRes = await chatP;
      if (gen !== loadGen.current) return;
      setProfileSummary(chatRes.profile_summary);
      setProfileApproved(chatRes.profile_approved);
      // A refresh mid-turn must not wipe the optimistic message the human just sent.
      // Only server rows never seen this session can be the persisted copy of a pending
      // message. Matching against older history drops the bubble when the same text was
      // sent before (their server timestamp is ahead of a skewed phone clock).
      const freshServer = chatRes.messages.filter((m) => !seenMessageIds.current.has(m.id));
      for (const m of chatRes.messages) seenMessageIds.current.add(m.id);
      setMessages((prev) => {
        const stillPending = prev.filter((m) => {
          if (!m.id.startsWith("pending-")) return false;
          const pendingTs = Date.parse(m.created_at);
          return !freshServer.some((s) => {
            if (s.role !== "user" || s.content !== m.content) return false;
            const serverTs = Date.parse(s.created_at);
            if (Number.isNaN(serverTs) || Number.isNaN(pendingTs)) return false;
            return serverTs >= pendingTs - 5000;
          });
        });
        return stillPending.length
          ? [...chatRes.messages, ...stillPending]
          : chatRes.messages;
      });
      setChatLoaded(true);
      const [outRes, incRes, convRes] = await restP;
      if (gen !== loadGen.current) return;
      setPendingOutreaches(outRes.pending_outreaches);
      setOutgoingRequests(outRes.outgoing_requests);
      setOutgoingNextOffset(outRes.next_offset);
      setOutgoingTotal(outRes.total_count);
      setNewOutgoing(outRes.new_count);
      setIncomingRequests(incRes.incoming_requests);
      setIncomingNextOffset(incRes.next_offset);
      setIncomingTotal(incRes.total_count);
      setNewIncoming(incRes.new_count);
      setConversations(convRes.conversations);
      const cacheUserId = getStoredUser()?.id;
      if (cacheUserId) {
        setStoredChatCache(cacheUserId, {
          messages: chatRes.messages,
          profile_summary: chatRes.profile_summary,
          profile_approved: chatRes.profile_approved,
          pending_outreaches: outRes.pending_outreaches,
        });
      }
    } catch (err) {
      if (gen !== loadGen.current) return;
      setChatLoaded(true);
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to load data",
      );
    } finally {
      if (gen === loadGen.current) setLoadingRequests(false);
    }
  }, []);

  // Compatibility settles asynchronously; refresh a couple of times while any row is provisional.
  const provisionalPolls = useRef(0);
  useEffect(() => {
    if (
      !incomingRequests.some(
        (req) => req.compatibility_status === "provisional",
      )
    ) {
      provisionalPolls.current = 0;
      return;
    }
    if (provisionalPolls.current >= 3) return;
    const timer = window.setTimeout(() => {
      provisionalPolls.current += 1;
      void loadWorkspaceData();
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [incomingRequests, loadWorkspaceData]);

  useEffect(() => {
    let mounted = true;
    async function boot() {
      try {
        // Never block the sign-in screen on a cold API or the demo list.
        api
          .getDemoUsers()
          .then((res) => {
            if (mounted) setDemoUsers(res.demo_users);
          })
          .catch(() => undefined);

        const token = getStoredToken();
        try {
          await consumeAuthCallback();
          setAuthError(null);
        } catch (err) {
          setAuthError(
            err instanceof Error ? err.message : "Google sign-in failed.",
          );
        }
        const supabaseToken =
          !token && isSupabaseAuthConfigured
            ? await getSupabaseAccessToken()
            : null;
        if (token || supabaseToken) {
          const meRes = await api.me();
          if (mounted) {
            setUser(meRes.user);
          }
        }
      } catch (err) {
        const status = (err as { status?: number } | null)?.status;
        if (status === 401) {
          setUser(null);
          await api.logout();
        } else if (mounted) {
          // Transient failure (offline, 5xx, asleep worker): keep the stored session
          // and say so, instead of destroying it and forcing a fresh sign-in.
          setAuthError(
            err instanceof Error && err.message
              ? `Couldn\u2019t reach NameOne (${err.message}). Your session is saved \u2014 try again.`
              : "Couldn\u2019t reach NameOne. Your session is saved \u2014 try again.",
          );
        }
      } finally {
        if (mounted) {
          setInitializing(false);
        }
      }
    }
    void boot();
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (user) {
      void loadWorkspaceData();
    }
  }, [user?.id, loadWorkspaceData]);

  useEffect(() => {
    if (!userId) return;
    const controller = new AbortController();
    // A deploy, sleep, or dropped socket ends the stream; back off and reopen until unmount.
    void (async () => {
      let delay = 1000;
      while (!controller.signal.aborted) {
        const startedAt = Date.now();
        try {
          await api.streamConversations((payload) => {
            setLiveMessage(payload);
            setConversations((prev) =>
              prev
                .map((item) =>
                  item.id === payload.conversation_id
                    ? {
                        ...item,
                        last_message: payload.message.body,
                        last_message_at: payload.message.created_at,
                        unread: payload.message.mine ? item.unread : item.unread + 1,
                      }
                    : item,
                )
                .sort((a, b) => b.last_message_at.localeCompare(a.last_message_at)),
            );
          }, controller.signal, (payload) => {
            setTypingEvent({ ...payload, at: Date.now() });
          });
          // Only a long-lived connection earns a reset; quick returns (401/429,
          // server errors) keep doubling toward the 30s cap below.
          if (Date.now() - startedAt > 30_000) delay = 1000;
        } catch {
          /* fall through to the wait below */
        }
        if (controller.signal.aborted) break;
        await new Promise((resolve) => setTimeout(resolve, delay));
        delay = Math.min(delay * 2, 30_000);
      }
    })();
    return () => controller.abort();
  }, [userId]);

  const refreshWorkspace = useCallback(() => {
    void loadWorkspaceData();
  }, [loadWorkspaceData]);

  const handleSendMessage = async (content: string) => {
    // Show the human's message immediately; the server copy replaces it when the turn ends.
    const optimisticId = `pending-${crypto.randomUUID()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: optimisticId,
        role: "user",
        content,
        metadata: {},
        created_at: new Date().toISOString(),
      },
    ]);
    setSendingChat(true);
    setChatStage("thinking");
    setStreamingText("");
    setErrorBanner(null);
    try {
      const res = await api.sendChatMessageStream(content, setChatStage, (fragment) =>
        setStreamingText((prev) => prev + fragment),
      );
      seenMessageIds.current.add(res.user_message.id);
      seenMessageIds.current.add(res.assistant_message.id);
      setMessages((prev) => [
        ...prev.filter(
          (m) =>
            m.id !== optimisticId &&
            m.id !== res.user_message.id &&
            m.id !== res.assistant_message.id,
        ),
        res.user_message,
        res.assistant_message,
      ]);
      setProfileSummary(res.profile_summary);
      setProfileApproved(res.profile_approved);
      // The reply is on screen now: clear the stage chip and streamed copy immediately,
      // or "Writing…" lingers under the finished message until the refresh below resolves.
      // Ending `sending` here too matters: with stage null the chip falls back to
      // "X is thinking…" for the whole refresh window.
      setChatStage(null);
      setStreamingText("");
      setSendingChat(false);
      // Refresh outgoing/incoming counts & lists
      const [meRes, outRes, incRes, convRes] = await Promise.all([
        api.me(),
        api.getOutgoingRequests(),
        api.getIncomingRequests(),
        api.getConversations(),
      ]);
      setUser(meRes.user);
      setPendingOutreaches(outRes.pending_outreaches);
      setOutgoingRequests(outRes.outgoing_requests);
      setOutgoingNextOffset(outRes.next_offset);
      setOutgoingTotal(outRes.total_count);
      setNewOutgoing(outRes.new_count);
      setIncomingRequests(incRes.incoming_requests);
      setIncomingNextOffset(incRes.next_offset);
      setIncomingTotal(incRes.total_count);
      setNewIncoming(incRes.new_count);
      setConversations(convRes.conversations);
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      setErrorBanner(
        err instanceof Error ? err.message : "Agent request failed",
      );
    } finally {
      setSendingChat(false);
      setChatStage(null);
      setStreamingText("");
    }
  };

  const handleClearChat = async () => {
    setErrorBanner(null);
    try {
      await api.clearChat();
      setMessages([]);
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Could not clear the chat",
      );
    }
  };

  const handleQuickApproveAndSend = async (
    pendingOutreachId?: string,
    selectedRecipientIds?: string[],
  ) => {
    setErrorBanner(null);
    try {
      await api.approveProfile(pendingOutreachId, selectedRecipientIds);
      await loadWorkspaceData();
    } catch (err) {
      setErrorBanner(
        err instanceof Error
          ? err.message
          : "Failed to approve what gets shared",
      );
    }
  };

  const handleRespondIncoming = async (
    requestId: string,
    decision: "accepted" | "declined",
  ) => {
    setErrorBanner(null);
    try {
      const res = await api.respondToRequest(requestId, decision);
      // A match leaves the inbox: you two talk in Messages from here.
      setIncomingRequests((prev) =>
        decision === "accepted"
          ? prev.filter((r) => r.id !== requestId)
          : prev.map((r) => (r.id === requestId ? res.request : r)),
      );
      const [meRes, convRes] = await Promise.all([
        api.me(),
        api.getConversations(),
      ]);
      setUser(meRes.user);
      setConversations(convRes.conversations);
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to update request",
      );
    }
  };

  const loadMoreIncoming = async () => {
    if (loadingMoreIncoming || incomingNextOffset == null) return;
    setLoadingMoreIncoming(true);
    try {
      const incRes = await api.getIncomingRequests(incomingNextOffset);
      setIncomingRequests((prev) => {
        const seen = new Set(prev.map((r) => r.id));
        return [...prev, ...incRes.incoming_requests.filter((r) => !seen.has(r.id))];
      });
      setIncomingNextOffset(incRes.next_offset);
      setIncomingTotal(incRes.total_count);
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to load requests",
      );
    } finally {
      setLoadingMoreIncoming(false);
    }
  };

  const loadMoreOutgoing = async () => {
    if (loadingMoreOutgoing || outgoingNextOffset == null) return;
    setLoadingMoreOutgoing(true);
    try {
      const outRes = await api.getOutgoingRequests(outgoingNextOffset);
      setOutgoingRequests((prev) => {
        const seen = new Set(prev.map((r) => r.id));
        return [...prev, ...outRes.outgoing_requests.filter((r) => !seen.has(r.id))];
      });
      setOutgoingNextOffset(outRes.next_offset);
      setOutgoingTotal(outRes.total_count);
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to load requests",
      );
    } finally {
      setLoadingMoreOutgoing(false);
    }
  };

  const handleSwitchDemoUser = async (email: string) => {
    if (!email || email === user?.email) return;
    setErrorBanner(null);
    try {
      const res = await api.demoLogin(email);
      setUser(res.user);
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to switch demo user",
      );
    }
  };

  const handleSignOut = async () => {
    // Invalidate any in-flight load first: a slow response must not resurrect this
    // account after sign-out, and no private state may leak into the next account.
    loadGen.current += 1;
    await api.logout();
    setUser(null);
    setProfileSummary(null);
    setProfileApproved(false);
    setMessages([]);
    setChatLoaded(false);
    setPendingOutreaches([]);
    setConversations([]);
    setOutgoingRequests([]);
    setIncomingRequests([]);
    setOutgoingTotal(0);
    setIncomingTotal(0);
    setNewOutgoing(0);
    setNewIncoming(0);
    setOutgoingNextOffset(null);
    setIncomingNextOffset(null);
    setReportTarget(null);
    setStreamingText("");
    setChatStage(null);
    seenMessageIds.current.clear();
    setActiveTab("chat");
  };

  if (initializing && !user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-stone-50 text-xs font-mono text-stone-500">
        Initializing NameOne...
      </div>
    );
  }

  if (!user) {
    return (
      <>
        <Suspense fallback={null}>
          <AuthGate
            demoUsers={demoUsers}
            initialError={authError}
            onAuthenticated={(u) => {
              setAuthError(null);
              setUser(u);
              setActiveTab("chat");
            }}
          />
        </Suspense>
        {resetToken && (
          <Suspense fallback={null}>
            <ResetPasswordDialog token={resetToken} onClose={() => setResetToken(null)} />
          </Suspense>
        )}
        {verifyNotice && (
          <div className="fixed bottom-4 left-1/2 z-50 -translate-x-1/2 rounded-lg bg-stone-900 px-4 py-2 text-[12px] text-stone-50">
            {verifyNotice}
            <button
              type="button"
              className="ml-3 underline"
              onClick={() => setVerifyNotice(null)}
            >
              Dismiss
            </button>
          </div>
        )}
      </>
    );
  }

  const openIncoming = () => {
    setActiveTab("incoming");
    setNewIncoming(0);
    void api.markIncomingSeen();
  };

  const openOutgoing = () => {
    setActiveTab("outgoing");
    setNewOutgoing(0);
    void api.markOutgoingSeen();
  };

  const pendingIncomingCount = incomingRequests.filter(
    (r) => r.status === "pending",
  ).length;

  return (
    <div
      className="fixed inset-x-0 flex overflow-hidden bg-white text-stone-900"
      style={{ top: "var(--app-top, 0px)", height: "var(--app-height, 100dvh)" }}
    >
      {/* Desktop rail: navigation lives here, the conversation owns the rest of the page. */}
      <aside
        style={{ width: sidebarWidth }}
        className="relative hidden shrink-0 flex-col border-r border-stone-300/70 bg-stone-300/60 dark:border-stone-300/30 dark:bg-stone-50 md:flex"
      >
        <div
          role="separator"
          aria-label="Resize sidebar"
          aria-orientation="vertical"
          onPointerDown={startSidebarDrag}
          className="group absolute inset-y-0 right-0 z-20 w-2 cursor-col-resize touch-none"
        >
          <span className="absolute inset-y-0 right-0 w-px bg-transparent transition-colors group-hover:bg-stone-400" />
        </div>
        <div
          className={`flex h-14 shrink-0 items-center gap-2.5 border-b border-stone-200/60 px-4 dark:border-stone-300/20 ${
            sidebarCollapsed ? "justify-center px-2" : ""
          }`}
        >
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-stone-900 text-stone-50">
            <Terminal className="h-3.5 w-3.5" />
          </div>
          {!sidebarCollapsed && (
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold tracking-tight">
                NameOne
              </div>
            </div>
          )}
        </div>

        <nav
          aria-label="Primary sections"
          className="flex-1 space-y-0.5 overflow-y-auto p-2"
        >
          {sidebarCollapsed ? (
            <div className="flex flex-col items-center gap-1">
              <IconNavButton
                active={activeTab === "chat"}
                label="Agent Chat"
                icon={<MessageSquare className="h-4 w-4" />}
                onClick={() => setActiveTab("chat")}
              />
              <IconNavButton
                active={activeTab === "messages"}
                label="Messages"
                icon={<MessageCircle className="h-4 w-4" />}
                badge={conversations.reduce((sum, item) => sum + item.unread, 0)}
                onClick={() => setActiveTab("messages")}
              />
              <IconNavButton
                active={activeTab === "incoming"}
                label="Incoming Requests"
                icon={<ArrowDownLeft className="h-4 w-4" />}
                badge={pendingIncomingCount}
                onClick={openIncoming}
              />
              <IconNavButton
                active={activeTab === "outgoing"}
                label="Outgoing Requests"
                icon={<ArrowUpRight className="h-4 w-4" />}
                badge={outgoingTotal}
                onClick={openOutgoing}
              />
            </div>
          ) : (
            <>
          <NavButton
            active={activeTab === "chat"}
            label="Agent Chat"
            icon={<MessageSquare className="h-4 w-4" />}
            onClick={() => setActiveTab("chat")}
          />
          <NavButton
            active={activeTab === "messages"}
            label="Messages"
            icon={<MessageCircle className="h-4 w-4" />}
            badge={conversations.reduce((sum, item) => sum + item.unread, 0)}
            onClick={() => setActiveTab("messages")}
          />
          <NavButton
            active={activeTab === "incoming"}
            label="Incoming Requests"
            icon={<ArrowDownLeft className="h-4 w-4" />}
            badge={pendingIncomingCount}
            dot={newIncoming > 0}
            onClick={openIncoming}
          />
          <NavButton
            active={activeTab === "outgoing"}
            label="Outgoing Requests"
            icon={<ArrowUpRight className="h-4 w-4" />}
            badge={outgoingTotal}
            dot={newOutgoing > 0}
            onClick={openOutgoing}
          />
            </>
          )}
        </nav>

        <div className="shrink-0 space-y-0.5 border-t border-stone-200/60 p-2">
          {demoUsers.length > 0 && !sidebarCollapsed && (
            <label className="block px-1 pb-1.5">
              <span className="sr-only">Switch user account</span>
              <select
                aria-label="Switch user account"
                value={
                  demoUsers.some((d) => d.email === user.email)
                    ? user.email
                    : ""
                }
                onChange={(e) => void handleSwitchDemoUser(e.target.value)}
                className="h-8 w-full rounded-lg border border-stone-200 bg-white px-2 text-[11px] text-stone-600 focus:outline-none focus:ring-1 focus:ring-stone-900"
              >
                {!demoUsers.some((d) => d.email === user.email) && (
                  <option value="">{user.display_name}</option>
                )}
                {demoUsers.map((d) => (
                  <option key={d.id} value={d.email}>
                    Demo: {d.display_name} — {d.agent_name}
                  </option>
                ))}
              </select>
            </label>
          )}

          <div className="relative">
            {accountOpen && (
              <>
                <div
                  className="fixed inset-0 z-30 cursor-default"
                  onClick={() => setAccountOpen(false)}
                />
                <div className="absolute bottom-full left-0 z-40 mb-2">
                  <AccountMenu
                    email={user.email}
                    plan={user.plan}
                    theme={theme}
                    onToggleTheme={() =>
                      setTheme(theme === "dark" ? "light" : "dark")
                    }
                    onSettings={() => {
                      setAccountOpen(false);
                      setActiveTab("account");
                    }}
                    onLogout={() => {
                      setAccountOpen(false);
                      void handleSignOut();
                    }}
                  />
                </div>
              </>
            )}
            <button
              type="button"
              onClick={() => setAccountOpen((v) => !v)}
              aria-label="Open account menu"
              aria-expanded={accountOpen}
              title={user.display_name}
              className={`mt-1 flex w-full items-center gap-2 border-t border-stone-200/60 px-2 pb-1 pt-2.5 text-left transition-colors hover:bg-stone-200/40 ${
                sidebarCollapsed ? "justify-center px-0" : ""
              } ${activeTab === "account" ? "bg-stone-200/60" : ""} ${
                accountOpen ? "bg-stone-200/60" : ""
              }`}
            >
              <Avatar
                name={user.display_name}
                userId={user.id}
                version={user.avatar_version}
                className="h-7 w-7 shrink-0 text-[11px]"
              />
              {!sidebarCollapsed && (
                <div className="min-w-0">
                  <div className="truncate text-xs font-medium text-stone-800">
                    {user.display_name}
                  </div>
                </div>
              )}
            </button>
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile bar: the same three destinations, compressed to icons. */}
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-stone-200/80 bg-white px-3 md:hidden">
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-stone-900 text-stone-50">
              <Terminal className="h-3.5 w-3.5" />
            </div>
            <span className="truncate text-sm font-semibold tracking-tight">
              NameOne
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-0.5">
            <IconNavButton
              active={false}
              label={
                theme === "dark"
                  ? "Switch to light mode"
                  : "Switch to dark mode"
              }
              icon={
                theme === "dark" ? (
                  <Sun className="h-4 w-4" />
                ) : (
                  <Moon className="h-4 w-4" />
                )
              }
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            />
          </div>
        </header>

        {user && user.email_verified === false && (
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-200">
            <span>
              Confirm your email before you can reach out to anyone.
            </span>
            <button
              type="button"
              onClick={() =>
                void api
                  .resendVerification()
                  .then(() => setVerifyNotice("Verification email sent."))
                  .catch(() => setVerifyNotice("Could not send the email."))
              }
              className="shrink-0 font-medium underline underline-offset-2"
            >
              Resend
            </button>
          </div>
        )}

        {errorBanner && (
          <div className="flex shrink-0 items-center justify-between gap-3 border-b border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-800 dark:border-rose-900/70 dark:bg-rose-950/40 dark:text-rose-300">
            <span>{errorBanner}</span>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="shrink-0 font-mono text-[11px] underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === "chat" && (
          <AgentChatSection
            agentName={user.agent_name}
            profileSummary={profileSummary}
            profileApproved={profileApproved}
            messages={messages}
            chatLoading={!chatLoaded}
            pendingOutreaches={pendingOutreaches}
            sending={sendingChat}
            stage={chatStage}
            streamingText={streamingText}
            onSendMessage={handleSendMessage}
            onOpenAboutYou={() => setAboutOpen(true)}
            onClearChat={handleClearChat}
            onQuickApproveAndSend={handleQuickApproveAndSend}
            onNavigateTab={setActiveTab}
            onboardingCompletedAt={user.onboarding_completed_at ?? null}
            onboardingGoals={user.onboarding_goals ?? []}
            onOnboardingSaved={() => void loadWorkspaceData()}
          />
        )}

        {activeTab === "messages" && (
          <div className="min-h-0 flex-1 bg-white dark:bg-stone-100">
            <div className="h-full w-full">
              <Suspense fallback={null}>
              <MessagesSection
                conversations={conversations}
                loading={loadingRequests}
                liveEvent={liveMessage}
                typingEvent={typingEvent}
                onRefresh={refreshWorkspace}
                onReport={(messageId, senderName) => {
                  const person = conversations
                    .map((item) => item.person)
                    .find((p) => p.display_name === senderName);
                  if (person) {
                    setReportTarget({
                      userId: person.id,
                      displayName: person.display_name,
                      messageId,
                    });
                  }
                }}
              />
              </Suspense>
            </div>
          </div>
        )}

        {activeTab === "account" && (
          <Suspense fallback={null}>
            <AccountPage
              user={user}
              onSignOut={() => void handleSignOut()}
              onDeleted={() => void handleSignOut()}
            />
          </Suspense>
        )}

        {activeTab !== "chat" &&
          activeTab !== "messages" &&
          activeTab !== "account" && (
          <div className="min-h-0 flex-1 overflow-y-auto bg-stone-50/60">
            <div className="mx-auto w-full max-w-3xl px-4 py-6">

              {activeTab === "outgoing" && (
                <Suspense fallback={null}>
                <OutgoingRequestsSection
                  requests={outgoingRequests}
                  totalCount={outgoingTotal}
                  loading={loadingRequests}
                  hasMore={outgoingNextOffset != null}
                  loadingMore={loadingMoreOutgoing}
                  onLoadMore={loadMoreOutgoing}
                  onGoToChat={() => setActiveTab("chat")}
                />
                </Suspense>
              )}

              {activeTab === "incoming" && (
                <Suspense fallback={null}>
                <IncomingRequestsSection
                  requests={incomingRequests}
                  totalCount={incomingTotal}
                  loading={loadingRequests}
                  hasMore={incomingNextOffset != null}
                  loadingMore={loadingMoreIncoming}
                  onLoadMore={loadMoreIncoming}
                  onRespond={handleRespondIncoming}
                  onReport={(userId, displayName) =>
                    setReportTarget({ userId, displayName })
                  }
                />
                </Suspense>
              )}
            </div>
          </div>
        )}

        {/* Bottom tabs: the native phone pattern, with labels and reachable targets. */}
        <nav
          aria-label="Primary sections"
          className="flex shrink-0 items-stretch gap-1 border-t border-stone-200/80 bg-white px-2 pb-[calc(env(safe-area-inset-bottom)+0.375rem)] pt-1.5 md:hidden"
        >
          <MobileTab
            active={activeTab === "chat"}
            label="Chat"
            icon={<MessageSquare className="h-5 w-5" />}
            onClick={() => setActiveTab("chat")}
          />
          <MobileTab
            active={activeTab === "messages"}
            label="Messages"
            icon={<MessageCircle className="h-5 w-5" />}
            badge={conversations.reduce((sum, item) => sum + item.unread, 0)}
            onClick={() => setActiveTab("messages")}
          />
          <MobileTab
            active={activeTab === "incoming"}
            label="Incoming"
            icon={<ArrowDownLeft className="h-5 w-5" />}
            badge={pendingIncomingCount}
            onClick={openIncoming}
          />
          <MobileTab
            active={activeTab === "outgoing"}
            label="Outgoing"
            icon={<ArrowUpRight className="h-5 w-5" />}
            badge={outgoingTotal}
            onClick={openOutgoing}
          />
          <MobileTab
            active={activeTab === "account"}
            label="Account"
            icon={<Settings2 className="h-5 w-5" />}
            onClick={() => setActiveTab("account")}
          />
        </nav>
      </div>

      {resetToken && (
        <Suspense fallback={null}>
          <ResetPasswordDialog token={resetToken} onClose={() => setResetToken(null)} />
        </Suspense>
      )}
      {user?.needs_age_attestation && (
        <Suspense fallback={null}>
        <AgeAttestationDialog
          onConfirmed={() => {
            void api
              .me()
              .then((r) => setUser(r.user))
              .catch(() => undefined);
            void loadWorkspaceData();
          }}
        />
        </Suspense>
      )}
      {verifyNotice && (
        <div className="fixed bottom-4 left-1/2 z-50 -translate-x-1/2 rounded-lg bg-stone-900 px-4 py-2 text-[12px] text-stone-50">
          {verifyNotice}
          <button
            type="button"
            className="ml-3 underline"
            onClick={() => setVerifyNotice(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      <Suspense fallback={null}>
        <AboutYouModal
          open={aboutOpen}
          summary={profileSummary}
          onClose={() => setAboutOpen(false)}
        />
      </Suspense>

      <Suspense fallback={null}>
        <ReportDialog
          target={reportTarget}
          onClose={() => setReportTarget(null)}
        />
      </Suspense>
    </div>
  );
}
