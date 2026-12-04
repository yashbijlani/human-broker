import React, { useState } from "react";
import {
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  Send,
  ShieldAlert,
} from "lucide-react";
import {
  type IntroductionRequestItem,
  type PendingOutreach,
  type ProfileSummary,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";
import { ApprovalCard } from "@/components/ApprovalCard";

interface OutgoingRequestsSectionProps {
  requests: IntroductionRequestItem[];
  pendingOutreaches: PendingOutreach[];
  totalCount: number;
  profileSummary: ProfileSummary | null;
  profileApproved: boolean;
  loading: boolean;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onOpenAboutYou: () => void;
  onApproveAndSend: (
    pendingOutreachId?: string,
    selectedRecipientIds?: string[],
  ) => Promise<void>;
  onGoToChat: () => void;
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
  pending: "Waiting for their reply",
  accepted: "They said yes",
  declined: "They passed",
};

export function OutgoingRequestsSection({
  requests,
  pendingOutreaches,
  totalCount,
  profileSummary,
  profileApproved,
  loading,
  hasMore,
  loadingMore,
  onLoadMore,
  onOpenAboutYou,
  onApproveAndSend,
  onGoToChat,
}: OutgoingRequestsSectionProps) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [approving, setApproving] = useState(false);

  const handleApprove = async (id: string, selectedIds?: string[]) => {
    setApproving(true);
    try {
      await onApproveAndSend(id, selectedIds);
    } finally {
      setApproving(false);
    }
  };

  if (loading) {
    return (
      <div className="py-20 text-center text-sm text-stone-500">
        One moment — gathering your introductions…
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold tracking-tight text-stone-900">
            Introductions you&apos;ve sent
          </h2>
          <p className="mt-0.5 text-[13px] text-stone-500">
            Your agent makes the first move. The other person decides.
          </p>
        </div>
        {totalCount > 0 && (
          <span className="shrink-0 text-[13px] text-stone-500">
            {totalCount} sent
          </span>
        )}
      </div>

      {pendingOutreaches.map((pending) => {
        const count = pending.selected_candidates.length;
        return (
          <section
            key={pending.id}
            className="rounded-2xl border border-amber-200/80 bg-amber-50/40 p-5 dark:border-amber-900/60 dark:bg-amber-950/30"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2 text-amber-800 dark:text-amber-200">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  <span className="text-[11.5px] font-medium">
                    Waiting for you
                  </span>
                </div>
                <h3 className="mt-1.5 text-[15px] font-semibold text-stone-900">
                  {count === 1
                    ? "One person picked — nothing sent yet"
                    : `${count} people picked — nothing sent yet`}
                </h3>
                <p className="mt-0.5 text-[13px] text-stone-600">
                  You asked for{" "}
                  <span className="text-stone-900">
                    &ldquo;{pending.search_intent}&rdquo;
                  </span>
                </p>
              </div>
              <button
                type="button"
                onClick={onOpenAboutYou}
                className="shrink-0 text-[12.5px] font-medium text-stone-600 underline-offset-4 hover:text-stone-900 hover:underline"
              >
                See what gets shared
              </button>
            </div>

            <ApprovalCard
              candidates={pending.selected_candidates}
              pendingId={pending.id}
              summary={profileSummary}
              summaryApproved={profileApproved}
              busy={approving}
              onApprove={(ids) => handleApprove(pending.id, ids)}
              onReviewSummary={onOpenAboutYou}
            />
          </section>
        );
      })}

      {requests.length === 0 && pendingOutreaches.length === 0 ? (
        <div className="rounded-2xl border border-stone-200/80 bg-white px-6 py-16 text-center">
          <Send className="mx-auto h-6 w-6 text-stone-400" />
          <h3 className="mt-3 text-[15px] font-medium text-stone-900">
            You haven&apos;t reached out to anyone yet
          </h3>
          <p className="mx-auto mt-1 max-w-sm text-[13px] leading-relaxed text-stone-500">
            Tell your agent who you&apos;re hoping to meet. It will find people
            and bring them back here for your approval first.
          </p>
          <Button
            variant="secondary"
            size="sm"
            className="mt-4"
            onClick={onGoToChat}
          >
            Ask your agent to find someone
            <ArrowUpRight className="h-3 w-3" />
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          {requests.map((req) => {
            const isExpanded = expandedId === req.id;
            return (
              <article
                key={req.id}
                data-testid="outgoing-request-card"
                className="rounded-2xl border border-stone-200/80 bg-white p-5 transition-colors hover:border-stone-300/90"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-1 items-start gap-3.5">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-stone-100 text-[13px] font-medium text-stone-700 dark:bg-stone-200/60 dark:text-stone-900">
                      {initials(req.recipient_name)}
                    </div>
                    <div className="min-w-0">
                      <h3 className="text-[15px] font-semibold text-stone-900">
                        {req.recipient_name}
                      </h3>
                      <p className="mt-0.5 text-[13px] text-stone-500">
                        You asked for{" "}
                        <span className="text-stone-700">
                          &ldquo;{req.search_intent}&rdquo;
                        </span>
                      </p>
                    </div>
                  </div>

                  <span
                    className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-1 text-[11.5px] font-medium ring-1 ring-inset ${
                      statusStyles[req.status]
                    }`}
                  >
                    {statusLabels[req.status]}
                  </span>
                </div>

                <div className="mt-3">
                  <p className="text-[12px] text-stone-400">
                    Why your agent picked {firstName(req.recipient_name)}
                  </p>
                  <p className="mt-1 text-[13.5px] leading-relaxed text-stone-700">
                    {req.sender_reason}
                  </p>
                </div>

                {req.status === "accepted" && req.counterparty_contact && (
                  <div className="mt-3 rounded-xl border border-emerald-200/80 bg-emerald-50/60 px-3.5 py-2.5 text-[13px] text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-200">
                    <span className="text-emerald-700 dark:text-emerald-300">
                      {firstName(req.recipient_name)} said yes — reach them
                      at{" "}
                    </span>
                    <span className="font-medium">
                      {req.counterparty_contact}
                    </span>
                  </div>
                )}

                <div className="mt-4 flex items-center justify-between gap-3 border-t border-stone-100 pt-3 text-[12px] text-stone-400">
                  <span>
                    Sent {formatWhen(req.created_at)}
                    {req.responded_at
                      ? ` · replied ${formatWhen(req.responded_at)}`
                      : ""}
                  </span>
                  <button
                    type="button"
                    onClick={() => setExpandedId(isExpanded ? null : req.id)}
                    className="inline-flex shrink-0 items-center gap-1 text-[12px] text-stone-500 underline-offset-4 hover:text-stone-900 hover:underline"
                  >
                    {isExpanded ? (
                      <>
                        Hide what was shared
                        <ChevronUp className="h-3.5 w-3.5" />
                      </>
                    ) : (
                      <>
                        What {firstName(req.recipient_name)}&apos;s agent saw
                        <ChevronDown className="h-3.5 w-3.5" />
                      </>
                    )}
                  </button>
                </div>

                {isExpanded && (
                  <div className="mt-3 rounded-xl border border-stone-200/80 bg-stone-50/70 p-4">
                    <ProfileSummaryView
                      summary={req.sender_profile_summary}
                      compact
                    />
                  </div>
                )}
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
    </div>
  );
}
