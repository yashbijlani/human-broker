import React, { useEffect } from "react";
import { Eye, X } from "lucide-react";
import { type ProfileSummary } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";

interface AboutYouModalProps {
  open: boolean;
  summary: ProfileSummary | null;
  approved: boolean;
  onClose: () => void;
}

export function AboutYouModal({ open, summary, approved, onClose }: AboutYouModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || !summary) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 dark:bg-black/70 backdrop-blur-[1px] p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl max-h-[85vh] flex flex-col rounded-lg border border-stone-200 bg-white shadow-xl overflow-hidden"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
          <div className="flex items-center gap-2.5">
            <Eye className="h-4 w-4 text-stone-700" />
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-stone-900">What your agent knows</h2>
                {!approved && <Badge variant="pending">Not yet approved</Badge>}
              </div>
              <p className="text-[11px] text-stone-500 mt-0.5">
                {summary.display_name} · updated through your conversations
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-stone-400 hover:bg-stone-200/60 hover:text-stone-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5">
          <div className="rounded-md border border-stone-200 bg-stone-50 p-4">
            <ProfileSummaryView summary={summary} />
          </div>
          <p className="mt-3 text-[11px] leading-relaxed text-stone-500">
            To change any of this, just tell your agent in chat — it updates what it knows
            from the conversation.
          </p>
        </div>

      </div>
    </div>
  );
}
