import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  ArrowRight,
  CircleHelp,
  LogOut,
  Moon,
  Settings2,
  Sparkles,
  Sun,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";

interface AccountMenuProps {
  email: string;
  plan?: string;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onSettings: () => void;
  onLogout: () => void;
}

const rowClass =
  "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] text-stone-600 transition-colors hover:bg-stone-200/50 hover:text-stone-900";

export function AccountMenu({
  email,
  plan,
  theme,
  onToggleTheme,
  onSettings,
  onLogout,
}: AccountMenuProps) {
  const [helpOpen, setHelpOpen] = useState(false);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [sent, setSent] = useState(false);

  const closeFeedback = () => {
    setFeedbackOpen(false);
    setHelpOpen(false);
    setSent(false);
  };

  useEffect(() => {
    if (!feedbackOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeFeedback();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [feedbackOpen]);

  const planLabel = plan ? plan.charAt(0).toUpperCase() + plan.slice(1) : "Free";

  const sendFeedback = () => {
    const subject = encodeURIComponent(`NameOne feedback from ${email}`);
    const body = encodeURIComponent(feedback.trim());
    window.location.href = `mailto:support@nameone.ai?subject=${subject}&body=${body}`;
    setSent(true);
  };

  return (
    <>
    <div className="relative w-72 rounded-2xl border border-stone-200 bg-white p-1.5 shadow-xl">
      <div className="px-2.5 pb-1.5 pt-2 text-xs text-stone-500">
        <span className="block truncate">{email}</span>
      </div>

      <button type="button" className={rowClass} onClick={onSettings}>
        <Settings2 className="h-4 w-4 shrink-0" />
        <span className="flex-1">Settings</span>
      </button>

      <button type="button" className={rowClass} onClick={onToggleTheme}>
        {theme === "dark" ? (
          <Sun className="h-4 w-4 shrink-0" />
        ) : (
          <Moon className="h-4 w-4 shrink-0" />
        )}
        <span className="flex-1">
          {theme === "dark" ? "Light mode" : "Dark mode"}
        </span>
      </button>

      <div className="relative">
        <button
          type="button"
          className={rowClass}
          aria-expanded={helpOpen}
          onClick={() => {
            setHelpOpen((v) => !v);
          }}
        >
          <CircleHelp className="h-4 w-4 shrink-0" />
          <span className="flex-1">Help</span>
          <ArrowRight className="h-4 w-4 shrink-0" />
        </button>

        {helpOpen && (
          <div className="absolute left-full top-0 z-50 ml-2 w-64 rounded-2xl border border-stone-200 bg-white p-1.5 shadow-xl">
            <a className={rowClass} href="/terms" target="_blank" rel="noreferrer">
              Terms of Service
            </a>
            <a className={rowClass} href="/privacy" target="_blank" rel="noreferrer">
              Privacy Policy
            </a>
            <a className={rowClass} href="/about">
              About
            </a>
            <button
              type="button"
              className={rowClass}
              onClick={() => {
                setSent(false);
                setFeedbackOpen(true);
                setHelpOpen(false);
              }}
            >
              Feedback
            </button>
          </div>
        )}
      </div>

      <div className="mx-2.5 my-1.5 border-t border-stone-200" />

      <a href="/pricing" className={rowClass}>
        <Sparkles className="h-4 w-4 shrink-0" />
        <span className="flex-1">{planLabel} plan</span>
        <span className="inline-flex items-center gap-1 text-xs font-medium text-stone-500">
          Upgrade <ArrowRight className="h-3.5 w-3.5" />
        </span>
      </a>

      <div className="mx-2.5 my-1.5 border-t border-stone-200" />

      <button type="button" className={rowClass} onClick={onLogout}>
        <LogOut className="h-4 w-4 shrink-0" />
        <span className="flex-1">Log out</span>
      </button>
    </div>

    {feedbackOpen &&
      createPortal(
        <div className="fixed inset-0 z-[70] flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/50" onClick={closeFeedback} />
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="feedback-title"
            className="relative w-full max-w-md rounded-2xl border border-stone-200 bg-stone-50 p-5 text-stone-900 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-1 flex items-start justify-between gap-3">
              <h2 id="feedback-title" className="text-base font-semibold">
                Send us feedback
              </h2>
              <button
                type="button"
                aria-label="Close feedback"
                className="rounded-md p-1 text-stone-500 transition-colors hover:bg-stone-200/60 hover:text-stone-900"
                onClick={closeFeedback}
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mb-3 text-xs leading-relaxed text-stone-500">
              Tell us what works, what's broken, or what you wish existed.
            </p>
            <label className="sr-only" htmlFor="feedback-text">
              What's on your mind?
            </label>
            <textarea
              id="feedback-text"
              value={feedback}
              onChange={(e) => {
                setFeedback(e.target.value);
                setSent(false);
              }}
              rows={6}
              autoFocus
              placeholder="Tell us what works, what's broken, what you wish existed…"
              className="w-full rounded-lg border border-stone-300 bg-stone-100 px-3 py-2 text-sm text-stone-900 outline-none focus:border-stone-500"
            />
            {sent ? (
              <>
                <p className="mt-3 text-xs leading-relaxed text-stone-500">
                  Thanks — your email app should have opened with the message ready to send.
                </p>
                <div className="mt-4 flex justify-end">
                  <Button type="button" size="sm" onClick={closeFeedback}>
                    Done
                  </Button>
                </div>
              </>
            ) : (
              <div className="mt-4 flex items-center justify-end gap-2">
                <Button type="button" variant="ghost" size="sm" onClick={closeFeedback}>
                  Cancel
                </Button>
                <Button
                  type="button"
                  size="sm"
                  disabled={feedback.trim().length === 0}
                  onClick={sendFeedback}
                >
                  Send feedback
                </Button>
              </div>
            )}
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
