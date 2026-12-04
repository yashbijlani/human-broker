import React, { useState } from "react";
import { Check, Inbox, X } from "lucide-react";
import { type IntroductionRequestItem } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { PersonProfileModal } from "@/components/PersonProfileModal";

interface IncomingRequestsSectionProps {
  requests: IntroductionRequestItem[];
  activeFilterInstruction: string | null;
  loading: boolean;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onRespond: (
    requestId: string,
    decision: "accepted" | "declined",
  ) => Promise<void>;
  onResetFilter: () => Promise<void>;
  onBlock: (userId: string, displayName: string) => void;
  onReport: (userId: string, displayName: string) => void;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}

function firstName(name: string): string {
  return name.split(/\s+/)[0] ?? name;
}

// The evaluator often opens with a label like "High technical synergy (92%):" — the score
// is already in the header, so the sentence reads better without it.
function humanizeExplanation(text: string): string {
  return text.replace(/^[^:()]{2,80}\(\s*\d{1,3}\s*%\)\s*:\s*/, "");
}

function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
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

export function IncomingRequestsSection({
  requests,
  activeFilterInstruction,
  loading,
  hasMore,
  loadingMore,
  onLoadMore,
  onRespond,
  onResetFilter,
  onBlock,
  onReport,
}: IncomingRequestsSectionProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [profileRequest, setProfileRequest] =
    useState<IntroductionRequestItem | null>(null);

  const handleDecision = async (
    id: string,
    decision: "accepted" | "declined",
  ) => {
    setBusyId(id);
    try {
      await onRespond(id, decision);
    } finally {
      setBusyId(null);
    }
  };

  if (loading) {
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
          <p className="mt-0.5 text-[13px] text-stone-500">
            People whose agent thought you two should meet. Nothing is hidden.
          </p>
        </div>
        {requests.length > 0 && (
          <span className="hidden shrink-0 text-[13px] text-stone-500 sm:inline">
            {requests.length} {requests.length === 1 ? "person" : "people"}
          </span>
        )}
      </div>

      {activeFilterInstruction && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stone-200/80 bg-stone-50 px-4 py-3">
          <p className="text-[13px] text-stone-600">
            Your agent reordered these after you said{" "}
            <span className="text-stone-900">
              &ldquo;{activeFilterInstruction}&rdquo;
            </span>
            .
          </p>
          <button
            type="button"
            onClick={() => void onResetFilter()}
            className="text-[12.5px] font-medium text-stone-600 underline-offset-4 hover:text-stone-900 hover:underline"
          >
            Back to the usual order
          </button>
        </div>
      )}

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
                  <div className="flex min-w-0 items-start gap-3.5">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-stone-100 text-[13px] font-medium text-stone-700 dark:bg-stone-200/60 dark:text-stone-900">
                      {initials(req.sender_name)}
                    </div>
                    <div className="min-w-0">
                      <h3 className="flex flex-wrap items-baseline gap-x-2 text-[15px] font-semibold text-stone-900">
                        <button
                          type="button"
                          onClick={() => setProfileRequest(req)}
                          className="text-left decoration-stone-300 underline-offset-4 hover:underline"
                        >
                          {req.sender_name}
                        </button>
                        <span className="text-[12px] font-normal text-stone-500">
                          {Math.round(req.compatibility_score ?? 0)}% match
                        </span>
                      </h3>
                      {headline && (
                        <p className="mt-0.5 line-clamp-2 text-[13px] text-stone-500">
                          {headline}
                        </p>
                      )}
                    </div>
                  </div>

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
                          onClick={() => handleDecision(req.id, "declined")}
                        >
                          <X className="h-3.5 w-3.5" />
                          No thanks
                        </Button>
                      </>
                    ) : (
                      <>
                        <span
                          className={`inline-flex items-center rounded-full px-2.5 py-1 text-[11.5px] font-medium ring-1 ring-inset ${
                            statusStyles[req.status]
                          }`}
                        >
                          {statusLabels[req.status]}
                        </span>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            handleDecision(
                              req.id,
                              req.status === "accepted"
                                ? "declined"
                                : "accepted",
                            )
                          }
                          className="text-[12px] text-stone-400 underline-offset-4 hover:text-stone-700 hover:underline"
                        >
                          {req.status === "accepted"
                            ? "Change to no"
                            : "Actually, introduce us"}
                        </button>
                      </>
                    )}
                  </div>
                </div>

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

                <div className="mt-4 border-t border-stone-100 pt-3">
                  <p className="text-[12px] text-stone-400">
                    {firstName(req.sender_name)}&apos;s agent wrote
                  </p>
                  <p className="mt-1 line-clamp-2 text-[12.5px] leading-relaxed text-stone-600">
                    {req.sender_reason}
                  </p>
                </div>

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
                  <span>Received {formatWhen(req.created_at)}</span>
                  <span className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => onReport(req.sender_id, req.sender_name)}
                      className="underline-offset-4 hover:text-rose-700 hover:underline dark:hover:text-rose-300"
                    >
                      Report
                    </button>
                    <button
                      type="button"
                      onClick={() => onBlock(req.sender_id, req.sender_name)}
                      className="underline-offset-4 hover:text-stone-900 hover:underline"
                    >
                      Block {firstName(req.sender_name)}
                    </button>
                  </span>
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
        agentHandle={profileRequest?.sender_agent_handle}
        summary={profileRequest?.sender_profile_summary}
        reason={profileRequest?.sender_reason}
        reasonLabel={
          profileRequest
            ? `Why ${firstName(profileRequest.sender_name)}'s agent reached out`
            : undefined
        }
        matchScore={profileRequest?.compatibility_score}
      />
    </div>
  );
}
