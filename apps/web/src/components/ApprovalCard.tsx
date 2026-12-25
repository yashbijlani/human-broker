import { DemoProfileChip } from "@/components/PersonProfileModal";
import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, ShieldAlert } from "lucide-react";
import { type PendingOutreach, type SharedProfileSummary } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";

function selectionKey(pendingId: string): string {
  return `hb-outreach-selection:${pendingId}`;
}

interface ApprovalCardProps {
  candidates: PendingOutreach["selected_candidates"];
  pendingId: string;
  summary?: SharedProfileSummary | null;
  summaryApproved?: boolean;
  busy?: boolean;
  onApprove: (selectedRecipientIds: string[]) => void;
}

export function ApprovalCard({
  candidates,
  pendingId,
  summary,
  summaryApproved = false,
  busy = false,
  onApprove,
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
    // Restore the user's tick choices when the component remounts (e.g. after a reload):
    // a stored empty array means "unchecked everyone", not "nothing stored yet".
    const offered = candidates.map((c) => c.recipient_user_id);
    let initial = offered;
    try {
      const raw = window.localStorage.getItem(selectionKey(pendingId));
      if (raw !== null) {
        const stored: unknown = JSON.parse(raw);
        if (Array.isArray(stored)) {
          initial = offered.filter((id) => stored.includes(id));
        }
      }
    } catch {
      initial = offered;
    }
    setSelected(initial);
  }, [candidates, pendingId]);

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id];
      try {
        window.localStorage.setItem(selectionKey(pendingId), JSON.stringify(next));
      } catch {
        // Storage unavailable (private mode): selection just won't survive a reload.
      }
      return next;
    });
  };

  return (
    <div className="mt-4 space-y-3 border-t border-amber-200/70 pt-4 dark:border-amber-900/50">
      {!summaryApproved && (
        <div className="space-y-0.5">
          <div className="flex items-center gap-1.5 text-[13px] font-medium text-stone-900">
            <ShieldAlert className="h-3.5 w-3.5 text-amber-700 dark:text-amber-300" />
            Before this goes out
          </div>
          <p className="text-[12.5px] leading-relaxed text-stone-600">
            Your agent shares this summary with the other person's agent. Uncheck anyone
            you'd rather skip.
          </p>
        </div>
      )}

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
                  {candidate.is_synthetic && <DemoProfileChip />}
                </span>
                <span className="mt-1 block leading-relaxed text-stone-600">
                  {candidate.sender_reason}
                </span>
                {candidate.evidence?.length ? (
                  <span className="mt-2 block space-y-1">
                    {candidate.evidence.map((line) => (
                      <span key={line} className="block text-[12px] leading-relaxed text-stone-500">
                        &ldquo;{line}&rdquo;
                      </span>
                    ))}
                  </span>
                ) : null}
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
          onClick={() => {
            try {
              window.localStorage.removeItem(selectionKey(pendingId));
            } catch {
              // ignore
            }
            onApprove(selected);
          }}
        >
          <CheckCircle2 className="h-3.5 w-3.5" />
          {busy
            ? "Sending…"
            : `Send ${selected.length} introduction${selected.length === 1 ? "" : "s"}`}
        </Button>
      </div>
    </div>
  );
}
