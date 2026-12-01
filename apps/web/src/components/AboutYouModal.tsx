import React from "react";
import { Eye, ShieldCheck, X } from "lucide-react";
import { type ProfileSummary } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";

interface AboutYouModalProps {
  open: boolean;
  summary: ProfileSummary | null;
  approved: boolean;
  onClose: () => void;
}

export function AboutYouModal({ open, summary, approved, onClose }: AboutYouModalProps) {
  if (!open || !summary) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/40 backdrop-blur-[1px] p-4">
      <div className="w-full max-w-xl max-h-[85vh] flex flex-col rounded-lg border border-stone-200 bg-white shadow-xl overflow-hidden">
        <div className="flex items-start justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
          <div className="flex items-center gap-2.5">
            <Eye className="h-4 w-4 text-stone-700" />
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-stone-900">What your agent knows</h2>
                {approved ? (
                  <Badge variant="accepted">
                    <ShieldCheck className="h-3 w-3" />
                    Shared when you reach out
                  </Badge>
                ) : (
                  <Badge variant="pending">Not yet approved</Badge>
                )}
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
          <div className="rounded-md border border-stone-200 bg-[#FAF9F6] p-4">
            <ProfileSummaryView summary={summary} />
          </div>
          <p className="mt-3 text-[11px] leading-relaxed text-stone-500">
            To change any of this, just tell your agent in chat — it updates what it knows
            from the conversation.
          </p>
        </div>

        <div className="flex justify-end border-t border-stone-200 px-5 py-3 bg-stone-50">
          <Button variant="secondary" size="sm" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </div>
  );
}
