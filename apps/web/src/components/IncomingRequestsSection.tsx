import React, { useState } from "react";
import { Check, Inbox, X } from "lucide-react";
import { Avatar } from "@/components/Avatar";
import { type IntroductionRequestItem } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { DemoProfileChip, PersonProfileModal } from "@/components/PersonProfileModal";
import { ProfileHover } from "@/components/ProfileHover";

interface IncomingRequestsSectionProps {
  requests: IntroductionRequestItem[];
  totalCount: number;
  loading: boolean;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onRespond: (
    requestId: string,
    decision: "accepted" | "declined",
    declineReason?: string,
  ) => Promise<void>;
  onReport: (userId: string, displayName: string) => void;
}

// The evaluator often opens with a label like "High technical synergy (92%):" — the score
// is already in the header, so the sentence reads better without it.
function humanizeExplanation(text: string): string {
  return text.replace(/^[^:()]{2,80}\(\s*\d{1,3}\s*%\)\s*:\s*/, "");
}


const statusStyles: Record<string, string> = {
  pending:
    "bg-amber-50 text-amber-800 ring-amber-200/70 dark:bg-amber-950/40 dark:text-amber-200 dark:ring-amber-900/60",
  accepted:
    "bg-emerald-50 text-emerald-800 ring-emerald-200/70 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900/60",
  declined:
    "bg-stone-100 text-stone-600 ring-stone-200/80 dark:text-stone-400 dark:ring-stone-200/20",
};

const statusLabels: Record<string, string> = {
  pending: "Waiting for your reply",
  accepted: "You said yes",
  declined: "You passed",
};

const DECLINE_REASONS: Array<[string, string]> = [
  ["not_relevant", "Not relevant"],
  ["wrong_intent", "Different intent"],
  ["too_far", "Too far"],
  ["not_my_type", "Not my type"],
  ["already_know", "Already know them"],
  ["other", "Something else"],
];

export function IncomingRequestsSection({
  requests,
  totalCount,
  loading,
  hasMore,
  loadingMore,
  onLoadMore,
  onRespond,
  onReport,
}: IncomingRequestsSectionProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [declineId, setDeclineId] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [profileRequest, setProfileRequest] =
    useState<IntroductionRequestItem | null>(null);

  const handleDecision = async (
    id: string,
    decision: "accepted" | "declined",
    declineReason?: string,
  ) => {
    setBusyId(id);
    try {
      await onRespond(id, decision, declineReason);
      setDeclineId(null);
    } finally {
      setBusyId(null);
    }
  };

  // A refresh with rows already on screen must not blank the tab back to a spinner.
  if (loading && requests.length === 0) {
    return (
      <div className="py-20 text-center text-sm text-stone-500">
        One moment — your agent is reading these…
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold tracking-tight text-stone-900">
            Introductions for you
          </h2>
        </div>
        {totalCount > 0 && (
          <span className="shrink-0 text-[13px] text-stone-500">
            {totalCount} received
          </span>
        )}
      </div>

      {requests.length === 0 ? (
        <div className="rounded-2xl border border-stone-200/80 bg-white px-6 py-16 text-center">
          <Inbox className="mx-auto h-6 w-6 text-stone-400" />
          <h3 className="mt-3 text-[15px] font-medium text-stone-900">
            No one has written to you yet
          </h3>
          <p className="mx-auto mt-1 max-w-sm text-[13px] leading-relaxed text-stone-500">
            When someone&apos;s agent thinks you two would get along, their
            introduction shows up here for you to accept or pass on.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {requests.map((req) => {
            const headline = req.sender_profile_summary?.headline;
            const busy = busyId === req.id;
            const expanded = expandedId === req.id;
            const explanation =
              req.compatibility_status === "provisional"
                ? "Your agent is still sizing this one up."
                : humanizeExplanation(req.compatibility_explanation ?? "");
            const longExplanation = explanation.length > 190;

            return (
              <article
                key={req.id}
                data-testid="incoming-request-card"
                className={`rounded-2xl border border-stone-200/80 bg-white p-5 transition-colors hover:border-stone-300/90 ${
                  req.status === "declined" ? "opacity-80" : ""
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <ProfileHover
                    name={req.sender_name}
                    userId={req.sender_id}
                    avatarVersion={req.sender_avatar_version}
                    summary={req.sender_profile_summary}
                    reason={req.sender_reason}
                    isSynthetic={req.sender_is_synthetic}
                  >
                  <div className="flex min-w-0 items-start gap-3.5">
                    <button
                      type="button"
                      onClick={() => setProfileRequest(req)}
                      aria-label={`View ${req.sender_name}'s profile`}
                      className="shrink-0 cursor-pointer rounded-full transition-transform hover:scale-105"
                    >
                      <Avatar
                        name={req.sender_name}
                        userId={req.sender_id}
                        version={req.sender_avatar_version}
                        className="h-10 w-10 text-[13px]"
                      />
                    </button>
                    <div className="min-w-0">
                      <h3 className="flex flex-wrap items-baseline gap-x-2 text-[15px] font-semibold text-stone-900">
                        <button
                          type="button"
                          onClick={() => setProfileRequest(req)}
                          className="text-left underline-offset-2 hover:underline hover:decoration-stone-400"
                        >
                          {req.sender_name}
                        </button>
                        {req.sender_is_synthetic && <DemoProfileChip />}
                      </h3>
                      {headline && (
                        <p className="mt-0.5 line-clamp-2 text-[13px] text-stone-500">
                          {headline}
                        </p>
                      )}
                    </div>
                  </div>
                  </ProfileHover>

                  <div className="flex shrink-0 items-center gap-2">
                    {req.status === "pending" ? (
                      <>
                        <Button
                          variant="success"
                          size="sm"
                          disabled={busy}
                          onClick={() => handleDecision(req.id, "accepted")}
                        >
                          <Check className="h-3.5 w-3.5" />
                          Introduce us
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={busy}
                          onClick={() => setDeclineId(req.id)}
                        >
                          <X className="h-3.5 w-3.5" />
                          No thanks
                        </Button>
                      </>
                    ) : (
                      <span
                        className={`inline-flex items-center rounded-full px-2.5 py-1 text-[11.5px] font-medium ring-1 ring-inset ${
                          statusStyles[req.status]
                        }`}
                      >
                        {statusLabels[req.status]}
                      </span>
                    )}
                  </div>
                </div>

                {req.status === "pending" && declineId === req.id && (
                  <div className="mt-3 flex flex-wrap items-center gap-1.5 rounded-lg border border-stone-200/80 bg-stone-50/70 px-2.5 py-2">
                    <span className="mr-1 text-[11.5px] text-stone-500">
                      What wasn&apos;t a fit?
                    </span>
                    {DECLINE_REASONS.map(([value, label]) => (
                      <button
                        key={value}
                        type="button"
                        disabled={busy}
                        onClick={() => void handleDecision(req.id, "declined", value)}
                        className="rounded-full border border-stone-200 bg-white px-2 py-0.5 text-[11.5px] text-stone-700 hover:border-stone-400 hover:text-stone-900 disabled:opacity-50"
                      >
                        {label}
                      </button>
                    ))}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setDeclineId(null)}
                      className="px-1.5 py-0.5 text-[11.5px] text-stone-500 underline-offset-2 hover:underline"
                    >
                      Cancel
                    </button>
                  </div>
                )}

                <p
                  className={`mt-3 text-[13.5px] leading-relaxed text-stone-700 ${
                    longExplanation && !expanded ? "line-clamp-3" : ""
                  }`}
                >
                  {explanation}
                </p>
                {longExplanation && (
                  <button
                    type="button"
                    onClick={() => setExpandedId(expanded ? null : req.id)}
                    className="mt-1 text-[12px] text-stone-500 underline-offset-4 hover:text-stone-900 hover:underline"
                  >
                    {expanded ? "Show less" : "Read more"}
                  </button>
                )}

                {req.status === "accepted" && req.counterparty_contact && (
                  <div className="mt-3 rounded-xl border border-emerald-200/80 bg-emerald-50/60 px-3.5 py-2.5 text-[13px] text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-200">
                    <span className="text-emerald-700 dark:text-emerald-300">
                      You&apos;re connected — say hello at{" "}
                    </span>
                    <span className="font-medium">
                      {req.counterparty_contact}
                    </span>
                  </div>
                )}

                <div className="mt-3 flex items-center justify-between gap-3 text-[12px] text-stone-400">
                  <button
                    type="button"
                    onClick={() => onReport(req.sender_id, req.sender_name)}
                    className="underline-offset-4 hover:text-rose-700 hover:underline dark:hover:text-rose-300"
                  >
                    Report
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {hasMore && (
        <div className="flex justify-center pt-1">
          <Button
            variant="outline"
            size="sm"
            onClick={onLoadMore}
            disabled={loadingMore}
          >
            {loadingMore ? "Loading…" : "Show older introductions"}
          </Button>
        </div>
      )}

      <PersonProfileModal
        open={Boolean(profileRequest)}
        onClose={() => setProfileRequest(null)}
        name={profileRequest?.sender_name ?? ""}
        userId={profileRequest?.sender_id}
        avatarVersion={profileRequest?.sender_avatar_version}
        summary={profileRequest?.sender_profile_summary}
        reason={profileRequest?.sender_reason}
        isSynthetic={profileRequest?.sender_is_synthetic}
      />
    </div>
  );
}
