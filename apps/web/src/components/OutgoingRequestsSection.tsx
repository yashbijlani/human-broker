import React, { useState } from "react";
import {
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FileText,
  Send,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import {
  type IntroductionRequestItem,
  type PendingOutreach,
  type ProfileSummary,
} from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";
import { ApprovalCard } from "@/components/ApprovalCard";

interface OutgoingRequestsSectionProps {
  requests: IntroductionRequestItem[];
  pendingOutreaches: PendingOutreach[];
  totalCount: number;
  profileSummary: ProfileSummary | null;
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

export function OutgoingRequestsSection({
  requests,
  pendingOutreaches,
  totalCount,
  profileSummary,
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
      <div className="py-16 text-center text-xs font-mono text-stone-400">
        Loading outgoing requests...
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-stone-900">
            Outgoing Introduction Requests
          </h2>
          <p className="text-xs text-stone-500">
            Requests initiated by your personal agent to other users&apos;
            agents.
          </p>
        </div>
        <span className="shrink-0 pt-0.5 font-mono text-xs text-stone-500">
          {totalCount} sent
        </span>
      </div>

      {/* Pending first outreach awaiting your approval */}
      {pendingOutreaches.map((pending) => (
        <Card
          key={pending.id}
          className="border-amber-200 dark:border-amber-900/60 bg-amber-50/40 dark:bg-amber-950/40 p-4 space-y-1"
        >
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <Badge variant="pending">
                  <ShieldAlert className="h-3 w-3" />
                  Waiting for your approval
                </Badge>
                <span className="text-xs font-medium text-stone-900">
                  {pending.selected_candidates.length === 1
                    ? "1 match selected"
                    : `${pending.selected_candidates.length} matches selected`}{" "}
                  — nothing sent yet
                </span>
              </div>
              <p className="text-xs text-stone-600">
                Search intent: &ldquo;{pending.search_intent}&rdquo;
              </p>
            </div>
            <Button variant="outline" size="sm" onClick={onOpenAboutYou}>
              <FileText className="h-3 w-3" />
              See what gets shared
            </Button>
          </div>

          <ApprovalCard
            candidates={pending.selected_candidates}
            pendingId={pending.id}
            summary={profileSummary}
            busy={approving}
            onApprove={(ids) => handleApprove(pending.id, ids)}
            onReviewSummary={onOpenAboutYou}
          />
        </Card>
      ))}

      {requests.length === 0 && pendingOutreaches.length === 0 ? (
        <Card className="p-10 text-center space-y-3 bg-white">
          <Send className="h-6 w-6 text-stone-400 mx-auto" />
          <div className="space-y-1">
            <h3 className="text-sm font-medium text-stone-900">
              No outgoing requests yet
            </h3>
            <p className="text-xs text-stone-500 max-w-md mx-auto leading-relaxed">
              Tell your personal agent in chat who you&apos;re looking to meet.
              It will search compatible profiles and send introduction requests
              to their agents.
            </p>
          </div>
          <Button variant="secondary" size="sm" onClick={onGoToChat}>
            Ask your agent to find someone
            <ArrowUpRight className="h-3 w-3" />
          </Button>
        </Card>
      ) : (
        <div className="space-y-3">
          {requests.map((req) => {
            const isExpanded = expandedId === req.id;
            return (
              <Card
                key={req.id}
                data-testid="outgoing-request-card"
                className="p-5 space-y-3 bg-white"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-semibold text-stone-900">
                        {req.recipient_name}
                      </h3>
                      <span className="font-mono text-xs text-stone-500 bg-stone-100 px-1.5 py-0.5 rounded">
                        {req.recipient_agent_handle}
                      </span>
                    </div>
                    <p className="text-xs text-stone-500 mt-0.5">
                      Search intent: &ldquo;{req.search_intent}&rdquo;
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    {req.status === "pending" && (
                      <Badge variant="pending">
                        <Clock className="h-3 w-3" />
                        Pending
                      </Badge>
                    )}
                    {req.status === "accepted" && (
                      <Badge variant="accepted">
                        <CheckCircle2 className="h-3 w-3" />
                        Accepted
                      </Badge>
                    )}
                    {req.status === "declined" && (
                      <Badge variant="declined">
                        <XCircle className="h-3 w-3" />
                        Declined
                      </Badge>
                    )}
                  </div>
                </div>

                <div className="rounded-md bg-stone-50 border border-stone-200/70 p-3 space-y-1">
                  <div className="text-[11px] font-medium uppercase tracking-wider text-stone-400">
                    Why your agent selected {req.recipient_name}
                  </div>
                  <p className="text-xs text-stone-700 leading-relaxed">
                    {req.sender_reason}
                  </p>
                </div>

                {req.status === "accepted" && req.counterparty_contact && (
                  <div className="rounded-md border border-emerald-200 dark:border-emerald-900/70 bg-emerald-50/60 dark:bg-emerald-950/40 px-3 py-2 text-xs text-emerald-900 dark:text-emerald-200">
                    <span className="font-medium">Connected — reach out: </span>
                    <span className="font-mono">
                      {req.counterparty_contact}
                    </span>
                  </div>
                )}

                <div className="flex items-center justify-between pt-1 text-[11px] text-stone-400">
                  <span>
                    Sent{" "}
                    {new Date(req.created_at).toLocaleString([], {
                      month: "short",
                      day: "numeric",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                    {req.responded_at
                      ? ` · Responded ${new Date(
                          req.responded_at,
                        ).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}`
                      : ""}
                  </span>
                  <button
                    type="button"
                    onClick={() => setExpandedId(isExpanded ? null : req.id)}
                    className="inline-flex items-center gap-1 text-xs text-stone-600 hover:text-stone-900"
                  >
                    {isExpanded ? (
                      <>
                        Hide what you shared{" "}
                        <ChevronUp className="h-3.5 w-3.5" />
                      </>
                    ) : (
                      <>
                        See what you shared{" "}
                        <ChevronDown className="h-3.5 w-3.5" />
                      </>
                    )}
                  </button>
                </div>

                {isExpanded && (
                  <div className="rounded-md border border-stone-200 bg-stone-50/70 p-3.5">
                    <div className="text-[11px] font-mono text-stone-400 mb-2">
                      What you shared with their agent:
                    </div>
                    <ProfileSummaryView
                      summary={req.sender_profile_summary}
                      compact
                    />
                  </div>
                )}
              </Card>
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
            {loadingMore ? "Loading..." : "Load older requests"}
          </Button>
        </div>
      )}
    </div>
  );
}
