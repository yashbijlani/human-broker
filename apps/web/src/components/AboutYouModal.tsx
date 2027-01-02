import React, { useEffect, useState } from "react";
import { Eye, X } from "lucide-react";
import { api, type ProfileSummary } from "@/lib/api";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";
import { DialogShell } from "@/components/ui/dialog";

interface AboutYouModalProps {
  open: boolean;
  summary: ProfileSummary | null;
  onClose: () => void;
  onReset?: (res: Awaited<ReturnType<typeof api.resetProfile>>) => void;
}

export function AboutYouModal({ open, summary, onClose, onReset }: AboutYouModalProps) {
  const [confirmReset, setConfirmReset] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setConfirmReset(false);
      setResetError(null);
    }
  }, [open]);

  if (!open || !summary) return null;

  const doReset = async () => {
    setResetting(true);
    setResetError(null);
    try {
      const res = await api.resetProfile();
      onReset?.(res);
      setConfirmReset(false);
    } catch (err) {
      setResetError(err instanceof Error ? err.message : "Reset failed. Please try again.");
    } finally {
      setResetting(false);
    }
  };

  return (
    <DialogShell labelledBy="about-you-title" onClose={onClose} panelClassName="w-full max-w-3xl max-h-[90vh]">
      <div className="flex items-start justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
        <div className="flex items-center gap-2">
          <Eye className="h-5 w-5 text-stone-700" />
          <div>
            <h2 id="about-you-title" className="text-base font-semibold text-stone-900">
              What your agent knows
            </h2>
          </div>
        </div>
        <button
          type="button"
          aria-label="Close"
          onClick={onClose}
          className="text-stone-500 hover:text-stone-800"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="flex-1 overflow-y-auto p-6">
        <div className="rounded-md border border-stone-200 bg-stone-50 p-5">
          <ProfileSummaryView summary={summary} />
        </div>
        {summary.sections?.length ? (
          <p className="mt-3 text-xs leading-relaxed text-stone-500">
            To change any of this, just tell your agent in chat — it updates what it
            knows from the conversation.
          </p>
        ) : null}
        <div className="mt-5 border-t border-stone-200 pt-4">
          {!confirmReset ? (
            <button
              type="button"
              onClick={() => setConfirmReset(true)}
              className="mt-3 rounded-md border border-stone-300 px-3.5 py-2 text-[13px] font-medium text-stone-700 hover:bg-stone-100"
            >
              Reset my agent&apos;s memory
            </button>
          ) : (
            <div className="mt-3 rounded-md border border-red-200 bg-red-50 p-4">
              <p className="text-xs leading-relaxed text-red-800">
                This permanently erases what your agent knows about you. This
                cannot be undone.
              </p>
              {resetError && (
                <p className="mt-2 text-xs text-red-700">{resetError}</p>
              )}
              <div className="mt-3 flex gap-2">
                <button
                  type="button"
                  onClick={() => setConfirmReset(false)}
                  disabled={resetting}
                  className="rounded-md border border-stone-300 bg-white px-3.5 py-2 text-[13px] font-medium text-stone-700 disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void doReset()}
                  disabled={resetting}
                  className="rounded-md bg-red-600 px-3.5 py-2 text-[13px] font-medium text-white disabled:opacity-50"
                >
                  {resetting ? "Resetting…" : "Reset everything"}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </DialogShell>
  );
}
