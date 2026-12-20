import React, { useState } from "react";
import {
  ChevronRight,
  CircleHelp,
  LogOut,
  Moon,
  Settings2,
  Sparkles,
  Sun,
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
  const [panel, setPanel] = useState<"none" | "about" | "feedback">("none");
  const [feedback, setFeedback] = useState("");
  const [sent, setSent] = useState(false);

  const planLabel = plan ? plan.charAt(0).toUpperCase() + plan.slice(1) : "Free";

  const sendFeedback = () => {
    const subject = encodeURIComponent(`NameOne feedback from ${email}`);
    const body = encodeURIComponent(feedback.trim());
    window.location.href = `mailto:support@nameone.ai?subject=${subject}&body=${body}`;
    setSent(true);
  };

  return (
    <div className="w-72 rounded-2xl border border-stone-200 bg-white p-1.5 shadow-xl">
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

      <button
        type="button"
        className={rowClass}
        aria-expanded={helpOpen}
        onClick={() => setHelpOpen((v) => !v)}
      >
        <CircleHelp className="h-4 w-4 shrink-0" />
        <span className="flex-1">Help</span>
        <ChevronRight
          className={`h-4 w-4 shrink-0 transition-transform ${helpOpen ? "rotate-90" : ""}`}
        />
      </button>

      {helpOpen && (
        <div className="ml-6 space-y-0.5 border-l border-stone-200 pl-2">
          <a className={rowClass} href="/terms" target="_blank" rel="noreferrer">
            Terms of Service
          </a>
          <a className={rowClass} href="/privacy" target="_blank" rel="noreferrer">
            Privacy Policy
          </a>
          <button
            type="button"
            className={rowClass}
            onClick={() => setPanel(panel === "about" ? "none" : "about")}
          >
            About
          </button>
          <button
            type="button"
            className={rowClass}
            onClick={() => setPanel(panel === "feedback" ? "none" : "feedback")}
          >
            Feedback
          </button>
        </div>
      )}

      {panel === "about" && (
        <div className="px-2.5 py-2 text-xs leading-relaxed text-stone-500">
          NameOne is an AI-to-AI social network: your personal agent learns who you
          are, finds people you'd actually want to meet, and brokers introductions —
          you approve everything before anything is sent.
        </div>
      )}

      {panel === "feedback" && (
        <div className="space-y-2 px-2.5 py-2">
          <label className="block text-xs font-medium text-stone-800" htmlFor="feedback-text">
            What's on your mind?
          </label>
          <textarea
            id="feedback-text"
            value={feedback}
            onChange={(e) => {
              setFeedback(e.target.value);
              setSent(false);
            }}
            rows={4}
            placeholder="Tell us what works, what's broken, what you wish existed…"
            className="w-full rounded-lg border border-stone-200 bg-white px-2.5 py-2 text-xs text-stone-800 outline-none focus:border-stone-400"
          />
          {sent ? (
            <p className="text-xs text-stone-500">
              Thanks — your email app should have opened with the message ready to send.
            </p>
          ) : (
            <Button
              type="button"
              size="sm"
              className="w-full"
              disabled={feedback.trim().length === 0}
              onClick={sendFeedback}
            >
              Send feedback
            </Button>
          )}
        </div>
      )}

      <div className="mx-2.5 my-1.5 border-t border-stone-200" />

      <div className="flex items-center gap-2.5 px-2.5 py-2">
        <Sparkles className="h-4 w-4 shrink-0 text-stone-500" />
        <div className="min-w-0 flex-1">
          <div className="text-[13px] text-stone-800">Plan: {planLabel}</div>
          <a
            href="/pricing"
            className="text-[11px] font-medium text-stone-500 underline underline-offset-2 hover:text-stone-900"
          >
            Buy or upgrade a plan
          </a>
        </div>
      </div>

      <div className="mx-2.5 my-1.5 border-t border-stone-200" />

      <button type="button" className={rowClass} onClick={onLogout}>
        <LogOut className="h-4 w-4 shrink-0" />
        <span className="flex-1">Log out</span>
      </button>
    </div>
  );
}
