import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, Eye, ShieldAlert } from "lucide-react";
import { type PendingOutreach, type SharedProfileSummary } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";

interface ApprovalCardProps {
  candidates: PendingOutreach["selected_candidates"];
  pendingId: string;
  summary?: SharedProfileSummary | null;
  summaryApproved?: boolean;
  busy?: boolean;
  onApprove: (selectedRecipientIds: string[]) => void;
  onReviewSummary: () => void;
}

export function ApprovalCard({
  candidates,
  pendingId,
  summary,
  summaryApproved = false,
  busy = false,
  onApprove,
  onReviewSummary,
}: ApprovalCardProps) {
  const [selected, setSelected] = useState<string[]>([]);
  // The parent re-fetches (and rebuilds `candidates` as a new array) on every poll. Seeding
  // selection from the array identity would silently re-tick anyone the user just unchecked.
  const seededFor = useRef<string | null>(null);

  useEffect(() => {
    if (seededFor.current === pendingId) {
      // Same outreach: keep the user's choices, only drop candidates that are gone.
      setSelected((prev) => {
        const offered = new Set(candidates.map((c) => c.recipient_user_id));
        const kept = prev.filter((id) => offered.has(id));
        return kept.length === prev.length ? prev : kept;
      });
      return;
    }
    seededFor.current = pendingId;
    setSelected(candidates.map((c) => c.recipient_user_id));
  }, [candidates, pendingId]);

  const toggle = (id: string) => {
    setSelected((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  return (
    <div className="mt-4 space-y-3 border-t border-amber-200/70 pt-4 dark:border-amber-900/50">
      <div className="space-y-0.5">
        <div className="flex items-center gap-1.5 text-[13px] font-medium text-stone-900">
          <ShieldAlert className="h-3.5 w-3.5 text-amber-700 dark:text-amber-300" />
          {summaryApproved ? "Ready when you are" : "Before this goes out"}
        </div>
        <p className="text-[12.5px] leading-relaxed text-stone-600">
          {summaryApproved
            ? "Uncheck anyone you'd rather skip, then send."
            : "Your agent shares this summary with the other person's agent. Uncheck anyone you'd rather skip."}
        </p>
      </div>

      {!summaryApproved && (
        <div className="max-h-52 overflow-y-auto rounded-xl border border-stone-200/80 bg-white p-4">
          <ProfileSummaryView summary={summary} compact />
        </div>
      )}

      <div className="space-y-2">
        {candidates.map((candidate) => {
          const checked = selected.includes(candidate.recipient_user_id);
          return (
            <label
              key={candidate.recipient_user_id}
              className={`flex cursor-pointer items-start gap-2.5 rounded-xl border border-stone-200/80 bg-white px-3.5 py-3 text-[13px] transition-opacity ${
                checked ? "" : "opacity-60"
              }`}
            >
              <input
                type="checkbox"
                checked={checked}
                onChange={() => toggle(candidate.recipient_user_id)}
                className="mt-1 h-3.5 w-3.5 accent-stone-900"
                aria-label={`Send to ${candidate.recipient_name}`}
              />
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-medium text-stone-900">
                    {candidate.recipient_name}
                  </span>
                  <span className="text-[11.5px] text-stone-500">
                    {Math.round(candidate.match_score)}% match
                  </span>
                </span>
                <span className="mt-1 block leading-relaxed text-stone-600">
                  {candidate.sender_reason}
                </span>
              </span>
            </label>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-2 pt-0.5">
        <Button
          variant="success"
          size="sm"
          disabled={busy || selected.length === 0}
          onClick={() => onApprove(selected)}
        >
          <CheckCircle2 className="h-3.5 w-3.5" />
          {busy
            ? "Sending…"
            : `Send ${selected.length} introduction${selected.length === 1 ? "" : "s"}`}
        </Button>
        <Button variant="outline" size="sm" onClick={onReviewSummary}>
          <Eye className="h-3 w-3" />
          See the full summary
        </Button>
      </div>
    </div>
  );
}
