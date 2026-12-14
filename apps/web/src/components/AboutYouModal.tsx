import React from "react";
import { Eye, X } from "lucide-react";
import { type ProfileSummary } from "@/lib/api";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";
import { DialogShell } from "@/components/ui/dialog";

interface AboutYouModalProps {
  open: boolean;
  summary: ProfileSummary | null;
  onClose: () => void;
}

export function AboutYouModal({ open, summary, onClose }: AboutYouModalProps) {
  if (!open || !summary) return null;

  return (
    <DialogShell labelledBy="about-you-title" onClose={onClose}>
        <div className="flex items-start justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
          <div className="flex items-center gap-2.5">
            <Eye className="h-4 w-4 text-stone-700" />
            <div>
              <div className="flex items-center gap-2">
                <h2 id="about-you-title" className="text-sm font-semibold text-stone-900">What your agent knows</h2>
              </div>
              <p className="text-[11px] text-stone-500 mt-0.5">
                {summary.display_name} · updated through your conversations
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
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

    </DialogShell>
  );
}
