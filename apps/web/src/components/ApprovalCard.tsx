import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, Eye, ShieldAlert } from "lucide-react";
import { type PendingOutreach, type SharedProfileSummary } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";

interface ApprovalCardProps {
  candidates: PendingOutreach["selected_candidates"];
  pendingId: string;
  summary?: SharedProfileSummary | null;
  busy?: boolean;
  onApprove: (selectedRecipientIds: string[]) => void;
  onReviewSummary: () => void;
}

export function ApprovalCard({
  candidates,
  pendingId,
  summary,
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
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  return (
    <Card className="mt-3.5 border-amber-200 bg-amber-50/50 dark:bg-amber-950/40 p-3.5 space-y-3">
      <div className="space-y-0.5">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-950 dark:text-amber-100">
          <ShieldAlert className="h-3.5 w-3.5 text-amber-700 dark:text-amber-300" />
          Review what gets shared before sending
        </div>
        <p className="text-xs text-amber-900/80 dark:text-amber-200/90 leading-relaxed">
          The other person&apos;s agent sees this summary of you. Uncheck anyone you
          don&apos;t want to contact.
        </p>
      </div>

      <div className="max-h-52 overflow-y-auto rounded border border-amber-200/80 dark:border-amber-900/60 bg-white p-3">
        <ProfileSummaryView summary={summary} compact />
      </div>

      <div className="space-y-1.5">
        {candidates.map((candidate) => {
          const checked = selected.includes(candidate.recipient_user_id);
          return (
            <label
              key={candidate.recipient_user_id}
              className="flex items-start gap-2 rounded border border-amber-200/70 bg-white px-2.5 py-2 text-xs cursor-pointer"
            >
              <input
                type="checkbox"
                checked={checked}
                onChange={() => toggle(candidate.recipient_user_id)}
                className="mt-0.5 h-3.5 w-3.5 accent-stone-900"
                aria-label={`Send to ${candidate.recipient_name}`}
              />
              <span className={checked ? "" : "opacity-50"}>
                <span className="font-medium text-stone-900">{candidate.recipient_name}</span>{" "}
                <span className="font-mono text-[11px] text-stone-400">
                  ({candidate.recipient_agent_handle})
                </span>
                <span className="float-right font-mono text-[11px] text-stone-500">
                  {candidate.match_score}%
                </span>
                <span className="block mt-0.5 text-stone-600 leading-relaxed">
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
            ? "Sending..."
            : `Approve & send ${selected.length} request${selected.length === 1 ? "" : "s"}`}
        </Button>
        <Button variant="outline" size="sm" onClick={onReviewSummary}>
          <Eye className="h-3 w-3" />
          See full summary
        </Button>
      </div>
    </Card>
  );
}
