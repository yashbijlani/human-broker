import { useCallback, useRef, useState } from "react";
import {
  api,
  getStoredChatCache,
  getStoredUser,
  setStoredChatCache,
  type ChatMessageItem,
  type ConversationItem,
  type IntroductionRequestItem,
  type PendingOutreach,
  type ProfileSummary,
} from "@/lib/api";

// Returning users paint instantly from the last cached chat payload; the
// workspace load that follows replaces it with fresh server state.
const CHAT_SEED = (() => {
  const cachedUser = getStoredUser();
  if (!cachedUser) return null;
  const cache = getStoredChatCache();
  return cache && cache.user_id === cachedUser.id ? cache : null;
})();
const CHAT_SEED_IDS = new Set(CHAT_SEED?.messages.map((m) => m.id) ?? []);

/** Server-backed workspace state: chat cache, request lists and the guarded loader. */
export function useWorkspaceData() {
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

  const [conversations, setConversations] = useState<ConversationItem[]>([]);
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
  const [loadingRequests, setLoadingRequests] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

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
      const freshServer = chatRes.messages.filter(
        (m) => !seenMessageIds.current.has(m.id),
      );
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

  return {
    profileSummary,
    setProfileSummary,
    profileApproved,
    setProfileApproved,
    messages,
    setMessages,
    chatLoaded,
    setChatLoaded,
    seenMessageIds,
    pendingOutreaches,
    setPendingOutreaches,
    conversations,
    setConversations,
    outgoingRequests,
    setOutgoingRequests,
    incomingRequests,
    setIncomingRequests,
    incomingNextOffset,
    setIncomingNextOffset,
    outgoingNextOffset,
    setOutgoingNextOffset,
    outgoingTotal,
    setOutgoingTotal,
    incomingTotal,
    setIncomingTotal,
    newIncoming,
    setNewIncoming,
    newOutgoing,
    setNewOutgoing,
    loadingRequests,
    setLoadingRequests,
    errorBanner,
    setErrorBanner,
    loadGen,
    loadWorkspaceData,
  };
}
