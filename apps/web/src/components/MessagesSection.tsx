import { DemoProfileChip } from "@/components/PersonProfileModal";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { linkifyText } from "@/lib/linkify";
import { ArrowLeft, ArrowUp, Flag, MessagesSquare, ShieldOff } from "lucide-react";

import { Avatar } from "@/components/Avatar";
import {
  api,
  type ConversationItem,
  type ConversationMessageItem,
} from "@/lib/api";

interface MessagesSectionProps {
  conversations: ConversationItem[];
  loading: boolean;
  liveEvent: {
    conversation_id: string;
    message: ConversationMessageItem;
    sender: { id: string; display_name: string };
  } | null;
  typingEvent?: {
    conversation_id: string;
    typing: boolean;
    sender: { id: string; display_name: string };
  } | null;
  openRequest?: { conversationId: string; nonce: number } | null;
  onSelectedConversationChange?: (conversationId: string | null) => void;
  onRefresh: () => void;
  onOutcomeFeedback?: (requestId: string, outcome: string) => Promise<void> | void;
  onReport: (messageId: string, senderName: string) => void;
}

function formatWhen(iso: string): string {
  const at = new Date(iso);
  const now = new Date();
  const sameDay = at.toDateString() === now.toDateString();
  return sameDay
    ? at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : at.toLocaleDateString([], { month: "short", day: "numeric" });
}

export function MessagesSection({
  conversations,
  loading,
  liveEvent,
  typingEvent,
  onRefresh,
  onOutcomeFeedback,
  onReport,
  openRequest,
  onSelectedConversationChange,
}: MessagesSectionProps) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ConversationMessageItem[]>([]);
  const [loadingThread, setLoadingThread] = useState(false);
  const [body, setBody] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [blockedIds, setBlockedIds] = useState<string[]>([]);
  const [peerTyping, setPeerTyping] = useState(false);
  const [outcomeBusy, setOutcomeBusy] = useState(false);
  const typingTimer = useRef<number | null>(null);
  const lastTypingSent = useRef(0);
  const typingActive = useRef(false);
  const threadRef = useRef<HTMLDivElement | null>(null);
  const onRefreshRef = useRef(onRefresh);
  onRefreshRef.current = onRefresh;
  const threadGen = useRef(0);
  const selectedIdRef = useRef<string | null>(null);
  useEffect(() => {
    onSelectedConversationChange?.(selectedId);
  }, [selectedId, onSelectedConversationChange]);

  useEffect(() => {
    if (openRequest && conversations.some((item) => item.id === openRequest.conversationId)) {
      setSelectedId(openRequest.conversationId);
    }
  }, [openRequest, conversations]);

  // Seed blocked state from the server: it must survive reload, not reset with the tab.
  useEffect(() => {
    api
      .getBlocks()
      .then((res) => setBlockedIds(res.blocks.map((b) => b.user_id)))
      .catch(() => undefined);
  }, []);
  const stickToBottom = useRef(true);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const selected = conversations.find((item) => item.id === selectedId) ?? null;

  const announceTyping = useCallback(
    (typing: boolean) => {
      if (!selectedId) return;
      if (typing === typingActive.current) return;
      typingActive.current = typing;
      void api.sendTyping(selectedId, typing);
    },
    [selectedId],
  );

  useEffect(() => {
    if (!typingEvent || typingEvent.conversation_id !== selectedId) return;
    setPeerTyping(typingEvent.typing);
    if (typingTimer.current) window.clearTimeout(typingTimer.current);
    if (typingEvent.typing) {
      // A heartbeat that stops arriving (tab closed mid-type) must not stick.
      typingTimer.current = window.setTimeout(() => setPeerTyping(false), 4000);
    }
  }, [typingEvent, selectedId]);

  useEffect(() => {
    if (!selectedId) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (document.querySelector('[role="dialog"]')) return;
      announceTyping(false);
      setSelectedId(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedId, announceTyping]);

  useEffect(() => {
    selectedIdRef.current = selectedId;
    setPeerTyping(false);
    typingActive.current = false;
    lastTypingSent.current = 0;
  }, [selectedId]);

  const openThread = useCallback(async (id: string) => {
    const gen = ++threadGen.current;
    selectedIdRef.current = id;
    setSelectedId(id);
    stickToBottom.current = true;
    setMessages([]);
    setLoadingThread(true);
    setError(null);
    const isCurrent = () => gen === threadGen.current && selectedIdRef.current === id;
    try {
      const res = await api.getConversationMessages(id);
      if (!isCurrent()) return;
      setMessages(res.messages);
      onRefreshRef.current();
      // Auto-focus only with a real keyboard; on touch it pops the keyboard unasked.
      if (!window.matchMedia("(pointer: coarse)").matches) {
        window.setTimeout(() => composerRef.current?.focus(), 0);
      }
    } catch (err) {
      if (!isCurrent()) return;
      setMessages([]);
      setError(err instanceof Error ? err.message : "Could not open the conversation");
    } finally {
      if (isCurrent()) setLoadingThread(false);
    }
  }, []);

  useEffect(() => {
    if (!liveEvent || liveEvent.conversation_id !== selectedId) return;
    setMessages((prev) =>
      prev.some((m) => m.id === liveEvent.message.id)
        ? prev
        : [...prev, liveEvent.message],
    );
    if (!liveEvent.message.mine) {
      // The thread is on screen, so it is read; this also tells the server.
      void api
        .getConversationMessages(liveEvent.conversation_id)
        .then(() => onRefreshRef.current())
        .catch(() => undefined);
    }
  }, [liveEvent, selectedId]);

  // Move the thread, not the page: scrolling the document drops the phone keyboard. The
  // extra frame matters because the newest bubble is measured after this effect runs.
  const pinThreadToBottom = useCallback(() => {
    requestAnimationFrame(() => {
      const el = threadRef.current;
      if (!el || !stickToBottom.current) return;
      el.scrollTop = el.scrollHeight;
    });
  }, []);

  useEffect(() => {
    pinThreadToBottom();
  }, [messages.length, loadingThread, pinThreadToBottom]);

  // Opening the keyboard shrinks the visible area; keep the last messages in view, the way a
  // messaging app does, unless the reader deliberately scrolled up.
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    viewport.addEventListener("resize", pinThreadToBottom);
    return () => viewport.removeEventListener("resize", pinThreadToBottom);
  }, [pinThreadToBottom]);

  const handleThreadScroll = () => {
    const el = threadRef.current;
    if (!el) return;
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  const send = async () => {
    const text = body.trim();
    if (!text || !selectedId || sending) return;
    setSending(true);
    setError(null);
    try {
      const res = await api.sendConversationMessage(selectedId, text);
      // The SSE echo can beat this response, so the row may already be on screen.
      setMessages((prev) =>
        prev.some((message) => message.id === res.message.id)
          ? prev
          : [...prev, res.message],
      );
      setBody("");
      announceTyping(false);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send that message");
    } finally {
      setSending(false);
      composerRef.current?.focus({ preventScroll: true });
    }
  };

  const blockPerson = async (personId: string) => {
    if (
      !window.confirm(
        "Block this person? The thread closes and neither of you can reach the other again.",
      )
    ) {
      return;
    }
    setError(null);
    try {
      await api.blockUser(personId);
      setBlockedIds((prev) => [...prev, personId]);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not block this person");
    }
  };

  const blocked = selected ? blockedIds.includes(selected.person.id) : false;

  return (
    <div className="flex h-full min-h-0">
      <div
        className={`w-full shrink-0 overflow-y-auto border-r border-stone-300/70 bg-stone-100 dark:border-stone-300/40 dark:bg-stone-200 md:w-80 ${
          selected ? "hidden md:block" : "block"
        }`}
      >
        <div className="px-4 py-4">
          <h2 className="text-[15px] font-semibold tracking-tight">Messages</h2>
          <p className="mt-0.5 text-[12px] text-stone-500">
            People you matched with.
          </p>
        </div>
        {loading && conversations.length === 0 ? (
          <p className="px-4 py-6 text-[13px] text-stone-500">Loading…</p>
        ) : conversations.length === 0 ? (
          <div className="mx-4 rounded-xl border border-stone-200/80 bg-white p-5 text-center">
            <MessagesSquare className="mx-auto h-5 w-5 text-stone-300" />
            <p className="mt-2 text-[13px] font-medium text-stone-900">
              No conversations yet
            </p>
            <p className="mt-1 text-[12px] leading-relaxed text-stone-500">
              When someone says yes to your agent, the thread opens here.
            </p>
          </div>
        ) : (
          <ul className="divide-y divide-stone-300/70 pb-2 dark:divide-stone-400/50">
            {conversations.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => void openThread(item.id)}
                  className={`flex w-full items-start gap-3 px-4 py-3 text-left transition-colors hover:bg-stone-200/70 dark:hover:bg-stone-300/70 ${
                    item.id === selectedId
                      ? "bg-stone-200 dark:bg-stone-300"
                      : item.unread > 0
                        ? "bg-white dark:bg-stone-300/70"
                        : !item.last_message
                          ? "bg-stone-200/50 dark:bg-stone-300/35"
                          : ""
                  }`}
                >
                  <Avatar
                    name={item.person.display_name}
                    userId={item.person.id}
                    version={item.person.avatar_version}
                    className="h-9 w-9 text-[12px]"
                  />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-baseline justify-between gap-2">
                      <span
                        className={`truncate text-[13px] text-stone-900 ${
                          item.unread > 0 ? "font-semibold" : "font-medium"
                        }`}
                      >
                        {item.person.display_name}
                      </span>
                      {item.person.is_synthetic && <DemoProfileChip />}
                    </span>
                    <span
                      className={`mt-0.5 block truncate text-[12px] ${
                        item.unread > 0
                          ? "font-medium text-stone-800 dark:text-stone-700"
                          : "text-stone-500"
                      }`}
                    >
                      {typingEvent?.conversation_id === item.id && typingEvent.typing
                        ? "typing…"
                        : item.last_message || "New match"}
                    </span>
                  </span>
                  {item.unread > 0 && (
                    <span className="mt-1 h-2.5 w-2.5 shrink-0 rounded-full bg-stone-900 ring-2 ring-white dark:bg-stone-900 dark:ring-stone-200" />
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className={`min-w-0 flex-1 flex-col ${selected ? "flex" : "hidden md:flex"}`}>
        {!selected ? (
          <div className="flex h-full items-center justify-center px-6 text-center">
            <p className="text-[13px] text-stone-500">
              Pick a person to start talking.
            </p>
          </div>
        ) : (
          <>
            <div className="flex h-14 shrink-0 items-center gap-2 border-b border-stone-200/70 px-3">
              <button
                type="button"
                onClick={() => setSelectedId(null)}
                aria-label="Back to conversations"
                className="rounded-md p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-900 md:hidden"
              >
                <ArrowLeft className="h-4 w-4" />
              </button>
              <Avatar
                name={selected.person.display_name}
                userId={selected.person.id}
                version={selected.person.avatar_version}
                className="h-7 w-7 text-[11px]"
              />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[13px] font-medium">
                  {selected.person.display_name}
                </p>
                <p className="truncate text-[11px] text-stone-500">
                  {selected.person.is_synthetic
                    ? "Demo profile — nobody is reading this"
                    : `@${selected.person.agent_handle}`}
                </p>
              </div>
              {!blockedIds.includes(selected.person.id) && (
                <button
                  type="button"
                  onClick={() => void blockPerson(selected.person.id)}
                  className="shrink-0 rounded-md px-2 py-1 text-[11.5px] text-stone-500 transition-colors hover:bg-stone-100 hover:text-rose-700 dark:hover:bg-stone-200/20 dark:hover:text-rose-300"
                >
                  Block
                </button>
              )}
            </div>

            <div
              ref={threadRef}
              onScroll={handleThreadScroll}
              data-testid="dm-thread"
              className="min-h-0 flex-1 overflow-y-auto px-4 py-5"
            >
              <div className="mx-auto flex w-full max-w-2xl flex-col gap-3">
                {selected?.matched_at && (
                  <div className="pb-1 text-center">
                    <p className="text-[11px] text-stone-500 dark:text-stone-400 dark:text-stone-500">
                      Matched {formatWhen(selected.matched_at)}
                    </p>
                    {selected.matched_reason && (
                      <p className="mx-auto mt-1 max-w-md text-[12px] italic leading-relaxed text-stone-500 dark:text-stone-400">
                        &ldquo;{selected.matched_reason}&rdquo;
                      </p>
                    )}
                  </div>
                )}
                {selected.request_id && !selected.outcome_feedback && (
                  <div className="mx-auto w-full max-w-md rounded-xl border border-stone-200/80 bg-stone-50/70 px-3.5 py-3 text-center">
                    <p className="text-[12px] font-medium text-stone-700">
                      Did this introduction go anywhere?
                    </p>
                    <div className="mt-2 flex flex-wrap justify-center gap-1.5">
                      {[
                        ["talking", "Still talking"],
                        ["met", "Met up"],
                        ["no_connection", "Didn't click"],
                      ].map(([value, label]) => (
                        <button
                          key={value}
                          type="button"
                          disabled={outcomeBusy}
                          onClick={async () => {
                            if (!selected.request_id || !onOutcomeFeedback) return;
                            setOutcomeBusy(true);
                            try {
                              await onOutcomeFeedback(selected.request_id, value);
                            } finally {
                              setOutcomeBusy(false);
                            }
                          }}
                          className="rounded-full border border-stone-200 bg-white px-2.5 py-1 text-[11.5px] text-stone-700 hover:border-stone-400 hover:text-stone-900 disabled:opacity-50"
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                {selected.request_id && selected.outcome_feedback && (
                  <p className="text-center text-[11px] text-stone-400">
                    Thanks — feedback saved.
                  </p>
                )}
                {loadingThread ? (
                  <p className="text-center text-[13px] text-stone-500">Opening…</p>
                ) : messages.length === 0 ? null : (
                  messages.map((message) => (
                    <div
                      key={message.id}
                      data-testid="direct-message"
                      className={`group flex items-center gap-2 ${
                        message.mine ? "justify-end" : "justify-start"
                      }`}
                    >
                      <div
                        className={`max-w-[80%] whitespace-pre-wrap rounded-[20px] px-4 py-2.5 text-[13.5px] leading-relaxed ${
                          message.mine
                            ? "rounded-br-md bg-stone-900 text-stone-50 dark:bg-stone-700 dark:text-stone-100"
                            : "rounded-bl-md bg-stone-200 text-stone-900 dark:bg-stone-300 dark:text-stone-800"
                        }`}
                      >
                        {linkifyText(message.body)}
                      </div>
                      {!message.mine && (
                        <button
                          type="button"
                          onClick={() =>
                            onReport(message.id, selected.person.display_name)
                          }
                          aria-label="Report message"
                          title="Report this message"
                          className="rounded-md p-2.5 text-stone-400 opacity-0 transition-opacity hover:bg-stone-100 hover:text-stone-700 focus:opacity-100 group-hover:opacity-100 [@media(pointer:coarse)]:opacity-100 dark:hover:bg-stone-200/20"
                        >
                          <Flag className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  ))
                )}
                {peerTyping && (
                  <div className="flex justify-start" data-testid="typing-indicator">
                    <div
                      aria-label="They are typing"
                      className="flex items-center gap-1 rounded-[20px] rounded-bl-md bg-stone-200 px-4 py-3 dark:bg-stone-300"
                    >
                      {[0, 1, 2].map((i) => (
                        <span
                          key={i}
                          className="h-1.5 w-1.5 animate-bounce rounded-full bg-stone-500 dark:bg-stone-600"
                          style={{ animationDelay: `${i * 150}ms` }}
                        />
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            {error && (
              <p className="px-4 pb-1 text-[12px] text-rose-700 dark:text-rose-300">
                {error}
              </p>
            )}

            {blocked ? (
              <div className="shrink-0 px-4 pb-4 pt-1">
                <p className="mx-auto flex w-full max-w-2xl items-center gap-2 rounded-xl border border-stone-200 bg-stone-100 px-4 py-3 text-[12.5px] text-stone-600">
                  <ShieldOff className="h-4 w-4 shrink-0" />
                  You blocked this person. The thread is closed.
                </p>
              </div>
            ) : (
            <div className="shrink-0 px-4 pb-4 pt-1">
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  void send();
                }}
                className="mx-auto flex w-full max-w-2xl items-end gap-2 rounded-[20px] border border-stone-300 bg-stone-100 p-2 transition-all focus-within:border-stone-900 focus-within:bg-stone-50 focus-within:shadow-md dark:border-stone-300 dark:bg-stone-200 dark:focus-within:border-stone-700 dark:focus-within:bg-stone-100 dark:focus-within:shadow-none"
              >
                <textarea
                  ref={composerRef}
                  value={body}
                  onChange={(event) => {
                    const value = event.target.value;
                    setBody(value);
                    if (!value.trim()) {
                      announceTyping(false);
                    } else {
                      const now = Date.now();
                      if (now - lastTypingSent.current > 2500) {
                        lastTypingSent.current = now;
                        typingActive.current = false;
                        announceTyping(true);
                      }
                    }
                  }}
                  onBlur={() => announceTyping(false)}
                  onKeyDown={(event) => {
                    if (event.nativeEvent.isComposing) return;
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      void send();
                    }
                  }}
                  rows={1}
                  maxLength={4000}
                  placeholder={`Message ${selected.person.display_name.split(" ")[0]}…`}
                  aria-label="Message"
                  enterKeyHint="send"
                  className="max-h-32 min-h-[36px] flex-1 resize-none border-0 bg-transparent px-2 py-1.5 text-[16px] outline-none placeholder:text-stone-400 sm:text-[13.5px]"
                />
                <button
                  type="submit"
                  disabled={sending || !body.trim()}
                  aria-label="Send message"
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-stone-900 text-stone-50 transition-all hover:scale-105 disabled:opacity-35 disabled:hover:scale-100 dark:bg-stone-900 dark:text-stone-100"
                  // A button takes focus on tap, which blurs the textarea and closes the
                  // keyboard mid-conversation. Keep the caret in the message box.
                  onPointerDown={(event) => event.preventDefault()}
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              </form>
            </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
