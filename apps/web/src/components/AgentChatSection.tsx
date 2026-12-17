import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  Sparkles,
  Terminal,
  Trash2,
} from "lucide-react";
import {
  type ChatMessageItem,
  type PendingOutreach,
  type ProfileSummary,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { linkifyText, MarkdownView } from "@/components/ui/markdown-view";
import { ApprovalCard } from "@/components/ApprovalCard";
import { GoalsChecklist, goalsPlainSentence } from "@/components/GoalsChecklist";

interface AgentChatSectionProps {
  agentName: string;
  profileSummary: ProfileSummary | null;
  profileApproved: boolean;
  messages: ChatMessageItem[];
  chatLoading?: boolean;
  pendingOutreaches: PendingOutreach[];
  sending: boolean;
  stage?: string | null;
  streamingText?: string;
  onSendMessage: (content: string) => Promise<void>;
  onOpenAboutYou: () => void;
  onClearChat: () => Promise<void>;
  onQuickApproveAndSend: (
    pendingOutreachId?: string,
    selectedRecipientIds?: string[],
  ) => Promise<void>;
  onNavigateTab: (tab: "chat" | "outgoing" | "incoming") => void;
  onboardingCompletedAt?: string | null;
  onboardingGoals?: string[];
  onOnboardingSaved?: () => void;
}

const SUGGESTED_PROMPTS = [
  "Introduce me to someone I'd actually enjoy meeting.",
  "I enjoy building local-first software, calm interfaces, and hiking on weekends.",
  "Find me a product designer or frontend architect interested in calm AI interfaces.",
  "Summarize and rank my incoming requests by technical collaboration fit.",
];

const COMPOSER_MIN_HEIGHT = 40;
const COMPOSER_MAX_HEIGHT = 160;

const STAGE_LABELS: Record<string, string> = {
  thinking: "Thinking…",
  reading: "Reading that…",
  remembering: "Updating what I know about you…",
  searching: "Looking through profiles…",
  ranking: "Choosing the right people…",
  writing: "Writing…",
};

export function AgentChatSection({
  agentName,
  profileSummary,
  profileApproved,
  messages,
  chatLoading = false,
  pendingOutreaches,
  sending,
  stage,
  streamingText = "",
  onSendMessage,
  onOpenAboutYou,
  onClearChat,
  onQuickApproveAndSend,
  onNavigateTab,
  onboardingCompletedAt = null,
  onboardingGoals = [],
  onOnboardingSaved,
}: AgentChatSectionProps) {
  const [input, setInput] = useState("");
  const [approvingId, setApprovingId] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [confirmingClear, setConfirmingClear] = useState(false);
  const [dismissedGoalsFor, setDismissedGoalsFor] = useState<string | null>(null);
  const streamRef = useRef<HTMLDivElement | null>(null);

  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
  const reopenMessageId = lastAssistant?.metadata?.show_goals_checklist
    ? lastAssistant.id
    : null;
  // First completion is required: no dismiss, composer stays locked until picked.
  // Later reopens (via chat) are dismissible.
  const goalsRequired = !onboardingCompletedAt;
  const goalsKey = reopenMessageId ?? "initial";
  const goalsVisible =
    goalsRequired || (reopenMessageId !== null && dismissedGoalsFor !== goalsKey);
  // After first-run goals are saved, the hero acknowledges the picks and offers
  // suggestions; the goals ride along with the first real message the human sends.
  const [ackGoals, setAckGoals] = useState<string[] | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  // Follow new messages only while the reader is already at the newest one.
  const stickToBottom = useRef(true);

  // Opening the chat should put the cursor where the human types, not just show the tab.
  // Browsers restore form state on reload/back-forward, which shows the previous prompt as if
  // it were still being typed; clear it explicitly once the page is live.
  useEffect(() => {
    const clearRestoredDraft = () => {
      setInput("");
      if (composerRef.current) composerRef.current.value = "";
    };
    clearRestoredDraft();
    // A phone should not raise the keyboard just because the tab was opened.
    if (!window.matchMedia("(pointer: coarse)").matches) {
      composerRef.current?.focus({ preventScroll: true });
    }
    window.addEventListener("pageshow", clearRestoredDraft);
    return () => window.removeEventListener("pageshow", clearRestoredDraft);
  }, []);

  // A half-armed clear button is a trap: Escape or a few idle seconds disarms it.
  useEffect(() => {
    if (!confirmingClear) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setConfirmingClear(false);
    };
    window.addEventListener("keydown", onKey);
    const timer = window.setTimeout(() => setConfirmingClear(false), 6000);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.clearTimeout(timer);
    };
  }, [confirmingClear]);

  // Keep the newest message in view by moving the transcript, never the page: a programmatic
  // document scroll is what drops the phone keyboard mid-conversation.
  const pinStreamToBottom = useCallback(() => {
    requestAnimationFrame(() => {
      const el = streamRef.current;
      if (!el || !stickToBottom.current) return;
      el.scrollTop = el.scrollHeight;
    });
  }, []);

  useEffect(() => {
    pinStreamToBottom();
  }, [messages.length, sending, stage, streamingText, pinStreamToBottom]);

  const handleStreamScroll = () => {
    const el = streamRef.current;
    if (!el) return;
    stickToBottom.current =
      el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  // The keyboard shrinking the viewport must not hide the messages above the composer.
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    viewport.addEventListener("resize", pinStreamToBottom);
    return () => viewport.removeEventListener("resize", pinStreamToBottom);
  }, [pinStreamToBottom]);

  const resizeComposer = (el: HTMLTextAreaElement | null) => {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(Math.max(el.scrollHeight, COMPOSER_MIN_HEIGHT), COMPOSER_MAX_HEIGHT)}px`;
  };

  const resetComposerHeight = () => {
    if (composerRef.current) {
      composerRef.current.style.height = `${COMPOSER_MIN_HEIGHT}px`;
    }
  };

  const submit = async (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed || sending) return;
    setInput("");
    resetComposerHeight();
    // A message the human just wrote is always worth following.
    stickToBottom.current = true;
    // On a phone the turn ends when you send: drop the keyboard so the reply is readable.
    // Re-focusing it afterwards (or keeping it) made it flicker shut and open again.
    const coarse = window.matchMedia("(pointer: coarse)").matches;
    if (coarse) composerRef.current?.blur();
    let content = trimmed;
    if (ackGoals && ackGoals.length > 0) {
      content = `I'm here to: ${goalsPlainSentence(ackGoals)}. ${trimmed}`;
      setAckGoals(null);
    }
    try {
      await onSendMessage(content);
    } finally {
      // Desktop keeps the caret where the human types; `preventScroll` keeps the page still.
      if (!coarse) composerRef.current?.focus({ preventScroll: true });
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await submit(input);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // Never submit mid-composition: on phone keyboards the "send" key also ends an IME.
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submit(input);
    }
  };

  const handleApproveClick = async (
    pendingId?: string,
    selectedIds?: string[],
  ) => {
    if (approvingId) return;
    setApprovingId(pendingId ?? "");
    try {
      await onQuickApproveAndSend(pendingId, selectedIds);
    } finally {
      setApprovingId(null);
    }
  };

  const handleClearClick = async () => {
    if (clearing || sending || messages.length === 0) return;
    setClearing(true);
    try {
      await onClearChat();
      setConfirmingClear(false);
    } finally {
      setClearing(false);
      // The confirm button disappears with the transcript; put the cursor back in the composer.
      composerRef.current?.focus({ preventScroll: true });
    }
  };

  const welcomeOnly =
    messages.length === 0 ||
    (messages.length === 1 &&
      messages[0].role === "assistant" &&
      messages[0].metadata?.intent === "welcome");
  const showHero = !chatLoading && welcomeOnly && !sending;

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col bg-white">
      {/* Conversation bar: the agent's identity and the two things that act on the transcript. */}
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-stone-200/70 bg-stone-300/60 px-4 dark:bg-stone-50">
        <div className="flex min-w-0 items-center gap-2 text-xs text-stone-600">
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
          <span className="truncate font-medium text-stone-900">
            {agentName}
          </span>
          <span className="hidden text-stone-300 sm:inline">·</span>
          <button
            type="button"
            onClick={onOpenAboutYou}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-transparent px-2 py-0.5 text-stone-500 transition-colors hover:border-stone-200 hover:bg-stone-50 hover:text-stone-900"
          >
            <BookOpen className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">What your agent knows</span>
            <span className="sm:hidden">Memory</span>
          </button>
        </div>

        {messages.length > 0 && (
          // The same button confirms in place: the second click lands under the cursor, so
          // clearing never requires moving the pointer across the header.
          <Button
            variant={confirmingClear ? "secondary" : "ghost"}
            size="sm"
            onClick={() => {
              if (confirmingClear) {
                void handleClearClick();
              } else {
                setConfirmingClear(true);
              }
            }}
            disabled={clearing || sending}
            title={
              confirmingClear
                ? "Click again to clear the conversation. Escape cancels."
                : "Clear the visible conversation. What your agent knows stays."
            }
            className={`w-28 shrink-0 justify-center ${
              confirmingClear
                ? "text-stone-900"
                : "text-stone-500 hover:text-stone-900"
            }`}
          >
            <Trash2 className="h-3 w-3" />
            {clearing
              ? "Clearing…"
              : confirmingClear
                ? "Confirm clear"
                : "Clear chat"}
          </Button>
        )}
      </div>

      {/* Transcript: a centered reading column, not a boxed widget. */}
      <div
        ref={streamRef}
        onScroll={handleStreamScroll}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6">
          {showHero && (
            <div className="mx-auto flex w-full max-w-xl flex-col items-center py-14 text-center">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-stone-900 text-stone-50">
                <Sparkles className="h-5 w-5" />
              </div>
              <h1 className="mt-5 text-2xl font-semibold tracking-tight text-stone-900">
                {goalsRequired && !ackGoals
                  ? "What are you looking for?"
                  : "Who should we look for?"}
              </h1>
              <p className="mt-2 max-w-md text-sm leading-relaxed text-stone-500">
                {goalsRequired && !ackGoals
                  ? "Pick all that apply — then I'll start finding people."
                  : ackGoals
                    ? `Got it — ${goalsPlainSentence(ackGoals)}. Pick a starting point:`
                    : `I'm ${agentName}. Tell me about yourself and who you'd like to meet.`}
              </p>
              {goalsRequired && !ackGoals ? (
                <div className="mt-8 w-full text-left">
                  <GoalsChecklist
                    variant="cards"
                    key={goalsKey}
                    initialGoals={onboardingGoals}
                    onComplete={async (goals) => {
                      setDismissedGoalsFor(goalsKey);
                      onOnboardingSaved?.();
                      setAckGoals(goals);
                    }}
                  />
                </div>
              ) : (
                <div className="mt-8 grid w-full gap-2 sm:grid-cols-2">
                  {SUGGESTED_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      disabled={sending}
                      onClick={() => void submit(prompt)}
                      className="rounded-xl border border-stone-200 bg-white px-3.5 py-3 text-left text-xs leading-relaxed text-stone-600 transition-colors hover:border-stone-300 hover:bg-stone-50 hover:text-stone-900 dark:border-stone-500 dark:bg-stone-200 dark:text-stone-600 dark:hover:border-stone-400 dark:hover:bg-stone-300"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {!showHero &&
            messages.map((msg) => {
            const isUser = msg.role === "user";
            const meta = msg.metadata || {};

            if (isUser) {
              return (
                <div key={msg.id} className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-md bg-stone-200 px-4 py-2.5 text-[13.5px] leading-relaxed text-stone-900 dark:bg-stone-500 dark:text-stone-100">
                    <p className="whitespace-pre-wrap">{linkifyText(msg.content)}</p>
                  </div>
                </div>
              );
            }

            return (
              <div key={msg.id} className="flex gap-3">
                <div className="mt-0.5 hidden h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-stone-900 text-stone-50 sm:flex">
                  <Terminal className="h-3.5 w-3.5" />
                </div>
                <div className="min-w-0 flex-1">
                  {meta.wiki_updated && (
                    <div className="mb-2 inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[10px] font-medium text-stone-600">
                      <Sparkles className="h-2.5 w-2.5" />
                      Updated what your agent knows
                      {meta.wiki_change_summary
                        ? ` · ${meta.wiki_change_summary}`
                        : ""}
                    </div>
                  )}

                  <div className="text-[13.5px] leading-relaxed text-stone-800">
                    <MarkdownView content={msg.content} />
                  </div>

                  {/* First outgoing request: review what is shared, deselect, approve.
                      Only while the draft is still active: the message metadata is permanent,
                      so after dispatch the card must not render (or re-send) again. */}
                  {meta.pending_outreach_id &&
                    pendingOutreaches.some(
                      (pending) => pending.id === meta.pending_outreach_id,
                    ) &&
                    (meta.matched_candidates?.length ?? 0) > 0 && (
                    <ApprovalCard
                      candidates={meta.matched_candidates ?? []}
                      pendingId={meta.pending_outreach_id ?? ""}
                      summary={profileSummary}
                      summaryApproved={profileApproved}
                      busy={approvingId === meta.pending_outreach_id}
                      onApprove={(ids) =>
                        handleApproveClick(meta.pending_outreach_id, ids)
                      }
                    />
                  )}

                  {/* Dispatched Requests Action Pill */}
                  {meta.dispatched_requests &&
                    meta.dispatched_requests.length > 0 && (
                      <div className="mt-3 flex items-center justify-between gap-2 border-t border-stone-100 pt-2.5">
                        <span className="text-xs text-stone-500">
                          {meta.dispatched_requests.length} introduction
                          request(s) sent to recipient agent(s)
                        </span>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => onNavigateTab("outgoing")}
                        >
                          View Outgoing Requests
                          <ArrowUpRight className="h-3 w-3" />
                        </Button>
                      </div>
                    )}

                  {/* Incoming Re-ranked Action Pill */}
                  {meta.incoming_reordered && (
                    <div className="mt-3 flex items-center justify-between gap-2 border-t border-stone-100 pt-2.5">
                      <span className="text-xs text-stone-500">
                        Incoming requests ranked by your preference
                      </span>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => onNavigateTab("incoming")}
                      >
                        View Incoming Requests
                        <ArrowUpRight className="h-3 w-3" />
                      </Button>
                    </div>
                  )}
                </div>
              </div>
            );
          })}

          {sending && streamingText && (
            <div className="flex gap-3">
              <div className="mt-0.5 hidden h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-stone-900 text-stone-50 sm:flex">
                <Terminal className="h-3.5 w-3.5" />
              </div>
              <div className="min-w-0 flex-1 text-[13.5px] leading-relaxed text-stone-800">
                <MarkdownView content={streamingText} />
              </div>
            </div>
          )}

          {sending && !streamingText && (
            <div className="flex gap-3">
              <div className="mt-0.5 hidden h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-stone-900 text-stone-50 sm:flex">
                <Terminal className="h-3.5 w-3.5" />
              </div>
              <div className="flex items-center gap-1 pt-1.5">
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-stone-400 [animation-delay:-0.24s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-stone-400 [animation-delay:-0.12s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-stone-400" />
                <span className="ml-1.5 text-[11px] text-stone-400">
                  {(stage && STAGE_LABELS[stage]) ?? `${agentName} is thinking…`}
                </span>
              </div>
            </div>
          )}

        </div>
      </div>

      {goalsVisible && !showHero && (
        <div className="shrink-0 bg-white px-4 pt-3 dark:bg-stone-100">
          <div className="mx-auto w-full max-w-3xl rounded-2xl border border-stone-300 bg-white p-4 dark:border-stone-500 dark:bg-stone-200">
            <div className="mb-2 flex items-start justify-between gap-3">
              <p className="text-sm font-medium text-stone-900 dark:text-stone-100">
                What are you looking for? Pick all that apply.
              </p>
              {!goalsRequired && (
                <button
                  type="button"
                  aria-label="Dismiss"
                  onClick={() => setDismissedGoalsFor(goalsKey)}
                  className="text-xs text-stone-400 hover:text-stone-700"
                >
                  ✕
                </button>
              )}
            </div>
            <GoalsChecklist
              key={goalsKey}
              initialGoals={onboardingGoals}
              onComplete={async (goals) => {
                setDismissedGoalsFor(goalsKey);
                onOnboardingSaved?.();
                if (goals.length > 0) {
                  await onSendMessage(`I'm here to: ${goalsPlainSentence(goals)}`);
                }
              }}
            />
          </div>
        </div>
      )}

      {/* Composer: docked at the bottom of the viewport, centered with the transcript. */}
      <div className="shrink-0 bg-white px-4 pb-4 pt-2 dark:bg-stone-100">
        <div className="mx-auto w-full max-w-3xl">
          <form
            onSubmit={handleSubmit}
            className="flex items-end gap-2 rounded-2xl border border-stone-300 bg-white p-2 shadow-[0_2px_12px_rgba(0,0,0,0.04)] transition-colors focus-within:border-stone-900 dark:border-stone-500 dark:bg-stone-200 dark:shadow-none dark:focus-within:border-stone-300"
          >
            <Textarea
              ref={composerRef}
              data-testid="chat-composer"
              aria-label="Message your agent"
              rows={1}
              name="chat-composer"
              autoComplete="off"
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                resizeComposer(e.currentTarget);
              }}
              onKeyDown={handleKeyDown}
              disabled={goalsRequired}
              placeholder={
                goalsRequired
                  ? "Pick what you're looking for above first…"
                  : "Tell me who you want to meet…"
              }
              enterKeyHint="send"
              className="min-h-[40px] max-h-40 resize-none border-0 bg-transparent px-2 py-2 text-[16px] shadow-none focus-visible:ring-0 sm:text-[13.5px]"
            />
            <Button
              type="submit"
              size="icon"
              disabled={sending || goalsRequired || !input.trim()}
              className="h-9 w-9 shrink-0 rounded-full bg-stone-900 text-stone-50 disabled:opacity-35 dark:bg-stone-900 dark:text-stone-100"
              title="Send message"
              aria-label="Send message"
            >
              <ArrowUp className="h-4 w-4" />
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}
