import React, { useEffect, useState } from "react";
import { Flag, X } from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { DialogShell } from "@/components/ui/dialog";

const REASONS = [
  ["spam", "Spam or mass outreach"],
  ["harassment", "Harassment or threats"],
  ["impersonation", "Impersonation"],
  ["inappropriate_profile", "Inappropriate profile content"],
  ["other", "Something else"],
] as const;

interface ReportDialogProps {
  target: { userId: string; displayName: string; messageId?: string } | null;
  onClose: () => void;
}

export function ReportDialog({ target, onClose }: ReportDialogProps) {
  const [reason, setReason] = useState<string>("spam");
  const [details, setDetails] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setSent(false);
    setBusy(false);
    setDetails("");
    setReason("spam");
    setError(null);
  }, [target?.userId, target?.messageId]);

  if (!target) return null;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.reportUser(target.userId, reason, details, target.messageId);
      setSent(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Report failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <DialogShell labelledBy="report-title" onClose={onClose}>
        <div className="flex items-start justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
          <div className="flex items-center gap-2">
            <Flag className="h-4 w-4 text-stone-700" />
            <div>
              <h2 id="report-title" className="text-sm font-semibold text-stone-900">
                {target.messageId ? "Report this message" : `Report ${target.displayName}`}
              </h2>
              <p className="text-[11px] text-stone-500">
                Reports are reviewed by the operator. The person is not notified.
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

        {sent ? (
          <div className="p-5 space-y-3">
            <div className="rounded bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/70 px-3 py-2 text-xs text-emerald-800 dark:text-emerald-300">
              Report submitted. Thank you — it helps keep introductions safe.
            </div>
            <div className="flex justify-end">
              <Button variant="secondary" size="sm" onClick={onClose}>
                Close
              </Button>
            </div>
          </div>
        ) : (
          <>
            <div className="p-5 space-y-3">
              {error && (
                <div className="rounded bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/70 px-3 py-2 text-xs text-rose-800 dark:text-rose-300">
                  {error}
                </div>
              )}
              <div className="space-y-1">
                <label htmlFor="report-reason" className="text-xs font-medium text-stone-700">Reason</label>
                <select
                  id="report-reason"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  className="h-8 w-full rounded border border-stone-200 bg-white px-2 text-xs text-stone-800"
                >
                  {REASONS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <label htmlFor="report-details" className="text-xs font-medium text-stone-700">Details (optional)</label>
                <Textarea
                  id="report-details"
                  value={details}
                  onChange={(e) => setDetails(e.target.value)}
                  placeholder="What happened?"
                  className="min-h-[80px] text-xs"
                  maxLength={4000}
                />
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 border-t border-stone-200 px-5 py-3 bg-stone-50">
              <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>
                Cancel
              </Button>
              <Button variant="danger" size="sm" onClick={submit} disabled={busy}>
                {busy ? "Submitting..." : "Submit report"}
              </Button>
            </div>
          </>
        )}
    </DialogShell>
  );
}
