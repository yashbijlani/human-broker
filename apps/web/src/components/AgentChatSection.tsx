import React, { useEffect, useRef, useState } from "react";
import { ArrowUpRight, BookOpen, Send, Sparkles, Trash2 } from "lucide-react";
import {
  type ChatMessageItem,
  type PendingOutreach,
  type ProfileSummary,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { MarkdownView } from "@/components/ui/markdown-view";
import { ApprovalCard } from "@/components/ApprovalCard";

interface AgentChatSectionProps {
  agentName: string;
  agentHandle: string;
  profileSummary: ProfileSummary | null;
  profileApproved: boolean;
  messages: ChatMessageItem[];
  pendingOutreaches: PendingOutreach[];
  sending: boolean;
  onSendMessage: (content: string) => Promise<void>;
  onOpenAboutYou: () => void;
  onClearChat: () => Promise<void>;
  onQuickApproveAndSend: (
    pendingOutreachId?: string,
    selectedRecipientIds?: string[]
  ) => Promise<void>;
  onNavigateTab: (tab: "chat" | "outgoing" | "incoming") => void;
}

const SUGGESTED_PROMPTS = [
  "What do you know about me?",
  "I enjoy building local-first software, calm interfaces, and hiking on weekends.",
  "Find me a product designer or frontend architect interested in calm AI interfaces.",
  "Summarize and rank my incoming requests by technical collaboration fit.",
];

export function AgentChatSection({
  agentName,
  agentHandle,
  profileSummary,
  profileApproved,
  messages,
  pendingOutreaches,
  sending,
  onSendMessage,
  onOpenAboutYou,
  onClearChat,
  onQuickApproveAndSend,
  onNavigateTab,
}: AgentChatSectionProps) {
  const [input, setInput] = useState("");
  const [approving, setApproving] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [confirmingClear, setConfirmingClear] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  // Opening the chat should put the cursor where the human types, not just show the tab.
  useEffect(() => {
    composerRef.current?.focus();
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

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, sending]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || sending) return;
    setInput("");
    await onSendMessage(trimmed);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      const trimmed = input.trim();
      if (!trimmed || sending) return;
      setInput("");
      void onSendMessage(trimmed);
    }
  };

  const handleApproveClick = async (pendingId?: string, selectedIds?: string[]) => {
    setApproving(true);
    try {
      await onQuickApproveAndSend(pendingId, selectedIds);
    } finally {
      setApproving(false);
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
      composerRef.current?.focus();
    }
  };

  return (
    <div className="flex flex-col h-[calc(100vh-7.5rem)] max-h-[820px]">
      {/* Persistent Memory Status Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-t-lg border border-b-0 border-stone-200/90 bg-white px-4 py-2.5">
        <div className="flex items-center gap-2 text-xs text-stone-600">
          <span className="h-2 w-2 rounded-full bg-emerald-50 dark:bg-emerald-950/400" />
          <span className="font-medium text-stone-900">{agentName}</span>
          <span className="font-mono text-[11px] text-stone-400">({agentHandle})</span>
          <span className="text-stone-300">·</span>
          <button
            type="button"
            onClick={onOpenAboutYou}
            className="inline-flex items-center gap-1 rounded-md border border-transparent px-2 py-0.5 text-stone-500 transition-colors hover:border-stone-200 hover:bg-stone-50 hover:text-stone-900"
          >
            <BookOpen className="h-3.5 w-3.5" />
            What your agent knows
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
            className={`w-28 justify-center ${
              confirmingClear ? "text-stone-900" : "text-stone-500 hover:text-stone-900"
            }`}
          >
            <Trash2 className="h-3 w-3" />
            {clearing ? "Clearing…" : confirmingClear ? "Confirm clear" : "Clear chat"}
          </Button>
        )}
      </div>

      {/* Chat Stream */}
      <div className="flex-1 overflow-y-auto border-x border-stone-200/90 bg-stone-50/60 px-4 py-5 space-y-4">
        {messages.map((msg) => {
          const isUser = msg.role === "user";
          const meta = msg.metadata || {};

          return (
            <div
              key={msg.id}
              className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
            >
              <div className="flex items-center gap-1.5 mb-1 px-1">
                <span className="font-mono text-[10px] uppercase tracking-wider text-stone-400">
                  {isUser ? "You" : agentHandle}
                </span>
                {meta.wiki_updated && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-stone-200/70 px-2 py-0.5 text-[10px] font-medium text-stone-700">
                    <Sparkles className="h-2.5 w-2.5" />
                    Updated what your agent knows
                    {meta.wiki_change_summary ? ` · ${meta.wiki_change_summary}` : ""}
                  </span>
                )}
              </div>

              <div
                className={`max-w-2xl rounded-lg px-4 py-3 text-sm ${
                  isUser
                    ? "bg-stone-900 text-stone-50 dark:bg-stone-300 dark:text-stone-950"
                    : "bg-white border border-stone-200/90 text-stone-800 shadow-[0_1px_2px_rgba(0,0,0,0.02)]"
                }`}
              >
                {isUser ? (
                  <p className="whitespace-pre-wrap leading-relaxed text-[13.5px]">
                    {msg.content}
                  </p>
                ) : (
                  <MarkdownView content={msg.content} />
                )}

                {/* First outgoing request: review what is shared, deselect, approve */}
                {!isUser && meta.requires_profile_approval && !profileApproved && (
                  <ApprovalCard
                    candidates={meta.matched_candidates ?? []}
                    pendingId={meta.pending_outreach_id ?? ""}
                    summary={profileSummary}
                    busy={approving}
                    onApprove={(ids) => handleApproveClick(meta.pending_outreach_id, ids)}
                    onReviewSummary={onOpenAboutYou}
                  />
                )}

                {/* Dispatched Requests Action Pill */}
                {!isUser &&
                  meta.dispatched_requests &&
                  meta.dispatched_requests.length > 0 && (
                    <div className="mt-3 pt-2.5 border-t border-stone-100 flex items-center justify-between gap-2">
                      <span className="text-xs text-stone-500">
                        {meta.dispatched_requests.length} introduction request(s) sent to recipient agent(s)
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
                {!isUser && meta.incoming_reordered && (
                  <div className="mt-3 pt-2.5 border-t border-stone-100 flex items-center justify-between gap-2">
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

        {sending && (
          <div className="flex items-start">
            <div className="rounded-lg border border-stone-200 bg-white px-4 py-2.5 text-xs text-stone-500 font-mono animate-pulse">
              {agentHandle} is thinking...
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Suggested Prompts + Input Composer */}
      <div className="rounded-b-lg border border-stone-200/90 bg-white p-3 space-y-2.5">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
          {SUGGESTED_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={sending}
              onClick={() => void onSendMessage(prompt)}
              className="shrink-0 rounded-full border border-stone-200 bg-stone-50/80 hover:bg-stone-100 px-2.5 py-1 text-[11px] text-stone-600 transition-colors"
            >
              {prompt}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="flex items-end gap-2">
          <Textarea
            ref={composerRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Tell your agent about yourself, who you want to meet, or how to rank incoming requests..."
            className="min-h-[54px] max-h-32 resize-none text-[13.5px]"
            disabled={sending}
          />
          <Button
            type="submit"
            disabled={sending || !input.trim()}
            className="h-[54px] px-4 shrink-0"
          >
            <Send className="h-4 w-4" />
            <span>Send</span>
          </Button>
        </form>
      </div>
    </div>
  );
}
