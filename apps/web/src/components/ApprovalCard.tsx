import React, { useEffect, useState } from "react";
import { CheckCircle2, FileText, ShieldAlert } from "lucide-react";
import { type PendingOutreach, type ProfileData } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { MarkdownView } from "@/components/ui/markdown-view";

interface ApprovalCardProps {
  candidates: PendingOutreach["selected_candidates"];
  pendingId: string;
  profile?: ProfileData | null;
  showProfilePreview?: boolean;
  busy?: boolean;
  onApprove: (selectedRecipientIds: string[]) => void;
  onReviewProfile: () => void;
}

export function ApprovalCard({
  candidates,
  pendingId,
  profile,
  showProfilePreview = true,
  busy = false,
  onApprove,
  onReviewProfile,
}: ApprovalCardProps) {
  const [selected, setSelected] = useState<string[]>([]);

  useEffect(() => {
    setSelected(candidates.map((c) => c.recipient_user_id));
  }, [candidates, pendingId]);

  const toggle = (id: string) => {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  return (
    <Card className="mt-3.5 border-amber-200 bg-amber-50/50 p-3.5 space-y-3">
      <div className="space-y-0.5">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-950">
          <ShieldAlert className="h-3.5 w-3.5 text-amber-700" />
          Review your shared profile.md before sending
        </div>
        <p className="text-xs text-amber-900/80 leading-relaxed">
          Your approved <code className="font-mono">profile.md</code> is shared with each selected
          person&apos;s agent. Uncheck anyone you don&apos;t want to contact.
        </p>
      </div>

      {showProfilePreview && profile && (
        <div className="max-h-44 overflow-y-auto rounded border border-amber-200/80 bg-white p-3">
          <MarkdownView content={profile.profile_markdown} />
        </div>
      )}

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
            ? "Approving & Dispatching..."
            : `Approve profile.md & Send ${selected.length} Request${selected.length === 1 ? "" : "s"}`}
        </Button>
        <Button variant="outline" size="sm" onClick={onReviewProfile}>
          <FileText className="h-3 w-3" />
          Edit profile.md first
        </Button>
      </div>
    </Card>
  );
}
