import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDownLeft,
  ArrowUpRight,
  MessageSquare,
  Moon,
  Settings2,
  Sun,
  Terminal,
  Users,
} from "lucide-react";
import {
  api,
  getStoredToken,
  type ChatMessageItem,
  type DemoUserOption,
  type IntroductionRequestItem,
  type PendingOutreach,
  type ProfileSummary,
  type UserSummary,
} from "@/lib/api";
import { consumeAuthCallback, getSupabaseAccessToken, isSupabaseAuthConfigured } from "@/lib/supabaseAuth";import { AgentChatSection } from "@/components/AgentChatSection";
import { AccountModal } from "@/components/AccountModal";
import { AuthGate } from "@/components/AuthGate";
import { IncomingRequestsSection } from "@/components/IncomingRequestsSection";
import { OutgoingRequestsSection } from "@/components/OutgoingRequestsSection";
import { AboutYouModal } from "@/components/AboutYouModal";
import { ReportDialog } from "@/components/ReportDialog";
import { Button } from "@/components/ui/button";

type SectionTab = "chat" | "outgoing" | "incoming";

export function App() {
  const [user, setUser] = useState<UserSummary | null>(null);
  const [demoUsers, setDemoUsers] = useState<DemoUserOption[]>([]);
  const [initializing, setInitializing] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<SectionTab>("chat");
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    typeof document !== "undefined" &&
    document.documentElement.classList.contains("dark")
      ? "dark"
      : "light"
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

  // A fresh sign-in always lands on the chat, regardless of the tab left behind.
  const userId = user?.id;
  useEffect(() => {
    if (userId) setActiveTab("chat");
  }, [userId]);

  // Agent Chat & profile-summary state
  const [profileSummary, setProfileSummary] = useState<ProfileSummary | null>(null);
  const [profileApproved, setProfileApproved] = useState(false);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [pendingOutreaches, setPendingOutreaches] = useState<PendingOutreach[]>([]);
  const [sendingChat, setSendingChat] = useState(false);

  // Requests state
  const [outgoingRequests, setOutgoingRequests] = useState<IntroductionRequestItem[]>([]);
  const [incomingRequests, setIncomingRequests] = useState<IntroductionRequestItem[]>([]);
  const [activeFilterInstruction, setActiveFilterInstruction] = useState<string | null>(null);
  const [incomingNextOffset, setIncomingNextOffset] = useState<number | null>(null);
  const [outgoingNextOffset, setOutgoingNextOffset] = useState<number | null>(null);
  const [outgoingTotal, setOutgoingTotal] = useState(0);
  const [newIncoming, setNewIncoming] = useState(0);
  const [newOutgoing, setNewOutgoing] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reportTarget, setReportTarget] = useState<{
    userId: string;
    displayName: string;
  } | null>(null);
  const [loadingRequests, setLoadingRequests] = useState(false);

  // "What your agent knows" modal + account modal
  const [aboutOpen, setAboutOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const loadWorkspaceData = useCallback(async () => {
    setLoadingRequests(true);
    setErrorBanner(null);
    try {
      const [meRes, chatRes, outRes, incRes] = await Promise.all([
        api.me(),
        api.getChatState(),
        api.getOutgoingRequests(),
        api.getIncomingRequests(),
      ]);
      setUser(meRes.user);
      setProfileSummary(chatRes.profile_summary);
      setProfileApproved(chatRes.profile_approved);
      setMessages(chatRes.messages);
      setPendingOutreaches(outRes.pending_outreaches);
      setOutgoingRequests(outRes.outgoing_requests);
      setOutgoingNextOffset(outRes.next_offset);
      setOutgoingTotal(outRes.total_count);
      setNewOutgoing(outRes.new_count);
      setIncomingRequests(incRes.incoming_requests);
      setIncomingNextOffset(incRes.next_offset);
      setNewIncoming(incRes.new_count);
      setActiveFilterInstruction(incRes.active_filter_instruction);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to load data");
    } finally {
      setLoadingRequests(false);
    }
  }, []);

  // Compatibility settles asynchronously; refresh a couple of times while any row is provisional.
  const provisionalPolls = useRef(0);
  useEffect(() => {
    if (!incomingRequests.some((req) => req.compatibility_status === "provisional")) {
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
          setAuthError(err instanceof Error ? err.message : "Google sign-in failed.");
        }
        const supabaseToken =
          !token && isSupabaseAuthConfigured ? await getSupabaseAccessToken() : null;
        if (token || supabaseToken) {
          const meRes = await api.me();
          if (mounted) {
            setUser(meRes.user);
          }
        }
      } catch {
        await api.logout();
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

  const handleSendMessage = async (content: string) => {
    setSendingChat(true);
    setErrorBanner(null);
    try {
      const res = await api.sendChatMessage(content);
      setMessages((prev) => [...prev, res.user_message, res.assistant_message]);
      setProfileSummary(res.profile_summary);
      setProfileApproved(res.profile_approved);
      // Refresh outgoing/incoming counts & lists
      const [meRes, outRes, incRes] = await Promise.all([
        api.me(),
        api.getOutgoingRequests(),
        api.getIncomingRequests(),
      ]);
      setUser(meRes.user);
      setPendingOutreaches(outRes.pending_outreaches);
      setOutgoingRequests(outRes.outgoing_requests);
      setOutgoingNextOffset(outRes.next_offset);
      setOutgoingTotal(outRes.total_count);
      setNewOutgoing(outRes.new_count);
      setIncomingRequests(incRes.incoming_requests);
      setIncomingNextOffset(incRes.next_offset);
      setNewIncoming(incRes.new_count);
      setActiveFilterInstruction(incRes.active_filter_instruction);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Agent request failed");
    } finally {
      setSendingChat(false);
    }
  };

  const handleClearChat = async () => {
    setErrorBanner(null);
    try {
      await api.clearChat();
      setMessages([]);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Could not clear the chat");
    }
  };

  const handleQuickApproveAndSend = async (
    pendingOutreachId?: string,
    selectedRecipientIds?: string[]
  ) => {
    setErrorBanner(null);
    try {
      await api.approveProfile(pendingOutreachId, selectedRecipientIds);
      await loadWorkspaceData();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to approve what gets shared");
    }
  };

  const handleRespondIncoming = async (
    requestId: string,
    decision: "accepted" | "declined"
  ) => {
    setErrorBanner(null);
    try {
      const res = await api.respondToRequest(requestId, decision);
      setIncomingRequests((prev) =>
        prev.map((r) => (r.id === requestId ? res.request : r))
      );
      const meRes = await api.me();
      setUser(meRes.user);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to update request");
    }
  };

  const handleResetIncomingFilter = async () => {
    setErrorBanner(null);
    try {
      await api.resetIncomingFilter();
      const incRes = await api.getIncomingRequests();
      setIncomingRequests(incRes.incoming_requests);
      setIncomingNextOffset(incRes.next_offset);
      setActiveFilterInstruction(incRes.active_filter_instruction);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to reset filter");
    }
  };

  const loadMoreIncoming = async () => {
    if (incomingNextOffset == null) return;
    setLoadingMore(true);
    try {
      const incRes = await api.getIncomingRequests(incomingNextOffset);
      setIncomingRequests((prev) => [...prev, ...incRes.incoming_requests]);
      setIncomingNextOffset(incRes.next_offset);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to load requests");
    } finally {
      setLoadingMore(false);
    }
  };

  const loadMoreOutgoing = async () => {
    if (outgoingNextOffset == null) return;
    setLoadingMore(true);
    try {
      const outRes = await api.getOutgoingRequests(outgoingNextOffset);
      setOutgoingRequests((prev) => [...prev, ...outRes.outgoing_requests]);
      setOutgoingNextOffset(outRes.next_offset);
      setOutgoingTotal(outRes.total_count);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to load requests");
    } finally {
      setLoadingMore(false);
    }
  };

  const handleBlock = async (userId: string, displayName: string) => {
    if (!window.confirm(`Block ${displayName}? They will be removed from your discovery and inbox.`)) {
      return;
    }
    setErrorBanner(null);
    try {
      await api.blockUser(userId);
      await loadWorkspaceData();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to block");
    }
  };

  const handleSwitchDemoUser = async (email: string) => {
    if (!email || email === user?.email) return;
    setErrorBanner(null);
    try {
      const res = await api.demoLogin(email);
      setUser(res.user);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to switch demo user");
    }
  };

  const handleSignOut = async () => {
    await api.logout();
    setUser(null);
    setProfileSummary(null);
    setProfileApproved(false);
    setMessages([]);
    setOutgoingRequests([]);
    setIncomingRequests([]);
  };

  if (initializing) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-stone-50 text-xs font-mono text-stone-500">
        Initializing Human Broker...
      </div>
    );
  }

  if (!user) {
    return (
      <AuthGate
        demoUsers={demoUsers}
        initialError={authError}
        onAuthenticated={(u) => {
          setAuthError(null);
          setUser(u);
          setActiveTab("chat");
        }}
      />
    );
  }

  const pendingIncomingCount = incomingRequests.filter(
    (r) => r.status === "pending"
  ).length;

  return (
    <div className="min-h-screen flex flex-col bg-stone-50 text-stone-900">
      {/* Minimal Top Bar */}
      <header className="sticky top-0 z-30 border-b border-stone-200/90 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-2.5">
          {/* Brand */}
          <div className="flex items-center gap-2.5">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-stone-900 text-stone-50">
              <Terminal className="h-3.5 w-3.5" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <span className="text-sm font-semibold tracking-tight text-stone-900">
                  Human Broker
                </span>
                <span className="hidden sm:inline-block font-mono text-[11px] text-stone-400">
                  /{user.agent_handle}
                </span>
              </div>
            </div>
          </div>

          {/* Strict Three-Section Navigation */}
          <nav
            aria-label="Primary sections"
            className="flex items-center rounded-lg border border-stone-200/90 bg-stone-100/70 p-0.5"
          >
            <button
              type="button"
              onClick={() => setActiveTab("chat")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
                activeTab === "chat"
                  ? "bg-white text-stone-900 shadow-sm dark:bg-stone-300 dark:shadow-none"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              <MessageSquare className="h-3.5 w-3.5" />
              <span>Agent Chat</span>
            </button>

            <button
              type="button"
              onClick={() => {
                setActiveTab("outgoing");
                setNewOutgoing(0);
                void api.markOutgoingSeen();
              }}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
                activeTab === "outgoing"
                  ? "bg-white text-stone-900 shadow-sm dark:bg-stone-300 dark:shadow-none"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              <ArrowUpRight className="h-3.5 w-3.5" />
              <span>Outgoing Requests</span>
              {(outgoingTotal > 0 || pendingOutreaches.length > 0) && (
                <span className="ml-0.5 rounded-full bg-stone-200/90 px-1.5 py-0.2 font-mono text-[10px] text-stone-700">
                  {outgoingTotal}
                </span>
              )}
              {newOutgoing > 0 && (
                <span
                  className="ml-0.5 h-1.5 w-1.5 rounded-full bg-rose-50 dark:bg-rose-950/400"
                  aria-label={`${newOutgoing} new responses`}
                />
              )}
            </button>

            <button
              type="button"
              onClick={() => {
                setActiveTab("incoming");
                setNewIncoming(0);
                void api.markIncomingSeen();
              }}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all ${
                activeTab === "incoming"
                  ? "bg-white text-stone-900 shadow-sm dark:bg-stone-300 dark:shadow-none"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              <ArrowDownLeft className="h-3.5 w-3.5" />
              <span>Incoming Requests</span>
              {pendingIncomingCount > 0 && (
                <span
                  className={`ml-0.5 rounded-full px-1.5 py-0.2 font-mono text-[10px] ${
                    pendingIncomingCount > 0
                      ? "bg-stone-900 text-stone-50"
                      : "bg-stone-200/90 text-stone-700"
                  }`}
                >
                  {pendingIncomingCount}
                </span>
              )}
              {newIncoming > 0 && (
                <span
                  className="ml-0.5 h-1.5 w-1.5 rounded-full bg-rose-50 dark:bg-rose-950/400"
                  aria-label={`${newIncoming} new requests`}
                />
              )}
            </button>
          </nav>

          {/* Right User / Demo Switcher */}
          <div className="flex items-center gap-2">
            {demoUsers.length > 0 && (
              <div className="flex items-center gap-1.5">
                <Users className="h-3.5 w-3.5 text-stone-400 hidden sm:inline" />
                <select
                  aria-label="Switch user account"
                  value={demoUsers.some((d) => d.email === user.email) ? user.email : ""}
                  onChange={(e) => void handleSwitchDemoUser(e.target.value)}
                  className="h-7 rounded border border-stone-200 bg-white px-2 text-xs text-stone-700 focus:outline-none focus:ring-1 focus:ring-stone-900"
                >
                  {!demoUsers.some((d) => d.email === user.email) && (
                    <option value="">{user.display_name}</option>
                  )}
                  {demoUsers.map((d) => (
                    <option key={d.id} value={d.email}>
                      Demo: {d.display_name} ({d.agent_handle})
                    </option>
                  ))}
                </select>
              </div>
            )}

            <Button
              variant="ghost"
              size="sm"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
              title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            >
              {theme === "dark" ? (
                <Sun className="h-3.5 w-3.5" />
              ) : (
                <Moon className="h-3.5 w-3.5" />
              )}
            </Button>

            <Button
              variant="ghost"
              size="sm"
              onClick={() => setAccountOpen(true)}
              title="Account settings"
            >
              <Settings2 className="h-3.5 w-3.5" />
              <span className="hidden md:inline">Account</span>
            </Button>
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-5">
        {errorBanner && (
          <div className="mb-4 flex items-center justify-between rounded-md border border-rose-200 dark:border-rose-900/70 bg-rose-50 dark:bg-rose-950/40 px-3.5 py-2 text-xs text-rose-800 dark:text-rose-300">
            <span>{errorBanner}</span>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="font-mono text-[11px] underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === "chat" && (
          <AgentChatSection
            agentName={user.agent_name}
            agentHandle={user.agent_handle}
            profileSummary={profileSummary}
            profileApproved={profileApproved}
            messages={messages}
            pendingOutreaches={pendingOutreaches}
            sending={sendingChat}
            onSendMessage={handleSendMessage}
            onOpenAboutYou={() => setAboutOpen(true)}
            onClearChat={handleClearChat}
            onQuickApproveAndSend={handleQuickApproveAndSend}
            onNavigateTab={setActiveTab}
          />
        )}

        {activeTab === "outgoing" && (
          <OutgoingRequestsSection
            requests={outgoingRequests}
            pendingOutreaches={pendingOutreaches}
            totalCount={outgoingTotal}
            profileSummary={profileSummary}
            loading={loadingRequests}
            hasMore={outgoingNextOffset != null}
            loadingMore={loadingMore}
            onLoadMore={loadMoreOutgoing}
            onOpenAboutYou={() => setAboutOpen(true)}
            onApproveAndSend={handleQuickApproveAndSend}
            onGoToChat={() => setActiveTab("chat")}
          />
        )}

        {activeTab === "incoming" && (
          <IncomingRequestsSection
            requests={incomingRequests}
            activeFilterInstruction={activeFilterInstruction}
            loading={loadingRequests}
            hasMore={incomingNextOffset != null}
            loadingMore={loadingMore}
            onLoadMore={loadMoreIncoming}
            onRespond={handleRespondIncoming}
            onResetFilter={handleResetIncomingFilter}
            onBlock={handleBlock}
            onReport={(userId, displayName) => setReportTarget({ userId, displayName })}
          />
        )}
      </main>

      <AboutYouModal
        open={aboutOpen}
        summary={profileSummary}
        approved={profileApproved}
        onClose={() => setAboutOpen(false)}
      />

      <AccountModal
        open={accountOpen}
        user={user}
        onClose={() => setAccountOpen(false)}
        onSignOut={() => {
          setAccountOpen(false);
          void handleSignOut();
        }}
        onDeleted={() => {
          setAccountOpen(false);
          void handleSignOut();
        }}
      />

      <ReportDialog target={reportTarget} onClose={() => setReportTarget(null)} />
    </div>
  );
}
