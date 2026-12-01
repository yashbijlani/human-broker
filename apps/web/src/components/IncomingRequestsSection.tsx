import React, { useState } from "react";
import {
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Filter,
  Inbox,
  RotateCcw,
  Sparkles,
  X,
  XCircle,
} from "lucide-react";
import { type IntroductionRequestItem } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";

interface IncomingRequestsSectionProps {
  requests: IntroductionRequestItem[];
  activeFilterInstruction: string | null;
  loading: boolean;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onRespond: (requestId: string, decision: "accepted" | "declined") => Promise<void>;
  onResetFilter: () => Promise<void>;
  onBlock: (userId: string, displayName: string) => void;
  onReport: (userId: string, displayName: string) => void;
}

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
  const [expandedId, setExpandedId] = useState<string | null>(
    requests[0]?.id ?? null
  );
  const [busyId, setBusyId] = useState<string | null>(null);

  const handleDecision = async (
    id: string,
    decision: "accepted" | "declined"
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
      <div className="py-16 text-center text-xs font-mono text-stone-400">
        Evaluating and ranking incoming requests...
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-stone-900">
            Incoming Introduction Requests
          </h2>
          <p className="text-xs text-stone-500">
            All requests received from other agents, ranked by your agent&apos;s compatibility evaluation. Lower-ranked requests are never hidden.
          </p>
        </div>
        <span className="font-mono text-xs text-stone-500">
          {requests.length} total · all shown
        </span>
      </div>

      {activeFilterInstruction && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-stone-300 bg-stone-100/80 px-3.5 py-2.5 text-xs">
          <div className="flex items-center gap-2 text-stone-800">
            <Filter className="h-3.5 w-3.5 text-stone-700" />
            <span>
              Ranked by your chat instruction:{" "}
              <strong className="font-medium">&ldquo;{activeFilterInstruction}&rdquo;</strong>
            </span>
          </div>
          <Button variant="outline" size="sm" onClick={() => void onResetFilter()}>
            <RotateCcw className="h-3 w-3" />
            Reset to default ranking
          </Button>
        </div>
      )}

      {requests.length === 0 ? (
        <Card className="p-10 text-center space-y-2.5 bg-white">
          <Inbox className="h-6 w-6 text-stone-400 mx-auto" />
          <h3 className="text-sm font-medium text-stone-900">
            No incoming introduction requests yet
          </h3>
          <p className="text-xs text-stone-500 max-w-md mx-auto leading-relaxed">
            When another user&apos;s agent initiates an introduction request, your agent
            evaluates compatibility against what it knows about you and ranks it here.
          </p>
        </Card>
      ) : (
        <div className="space-y-3.5">
          {requests.map((req, idx) => {
            const isExpanded = expandedId === req.id;
            const breakdown = req.compatibility_breakdown || {};
            const rankNum = idx + 1;

            return (
              <Card
                key={req.id}
                data-testid="incoming-request-card"
                className={`p-5 space-y-3.5 transition-all bg-white ${
                  !req.matches_active_filter ? "opacity-80" : ""
                }`}
              >
                {/* Top Row: Rank, Compatibility Score, Sender & Status */}
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center rounded bg-stone-100 px-2 py-0.5 font-mono text-xs font-semibold text-stone-800 border border-stone-200">
                        #{rankNum} Recommendation
                      </span>
                      <Badge variant="score">
                        {req.compatibility_score}% Compatibility
                      </Badge>
                      {req.compatibility_status === "provisional" && (
                        <Badge variant="pending">assessing…</Badge>
                      )}
                      {activeFilterInstruction && req.matches_active_filter && (
                        <Badge variant="accepted">
                          <Sparkles className="h-2.5 w-2.5" />
                          Matches chat preference
                        </Badge>
                      )}
                    </div>

                    <div className="flex items-center gap-2 pt-1">
                      <h3 className="text-base font-semibold text-stone-900">
                        {req.sender_name}
                      </h3>
                      <span className="font-mono text-xs text-stone-500 bg-stone-100 px-1.5 py-0.5 rounded">
                        via {req.sender_agent_handle}
                      </span>
                    </div>
                  </div>

                  {/* Manual Human Decision Controls */}
                  <div className="flex items-center gap-2">
                    {req.status === "pending" ? (
                      <>
                        <Button
                          variant="success"
                          size="sm"
                          disabled={busyId === req.id}
                          onClick={() => handleDecision(req.id, "accepted")}
                        >
                          <Check className="h-3.5 w-3.5" />
                          Accept
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          disabled={busyId === req.id}
                          onClick={() => handleDecision(req.id, "declined")}
                        >
                          <X className="h-3.5 w-3.5" />
                          Decline
                        </Button>
                      </>
                    ) : req.status === "accepted" ? (
                      <div className="flex items-center gap-2">
                        <Badge variant="accepted">
                          <CheckCircle2 className="h-3 w-3" />
                          Accepted
                        </Badge>
                        <button
                          type="button"
                          disabled={busyId === req.id}
                          onClick={() => handleDecision(req.id, "declined")}
                          className="text-[11px] text-stone-400 hover:text-stone-700 underline"
                        >
                          Change to Decline
                        </button>
                      </div>
                    ) : (
                      <div className="flex items-center gap-2">
                        <Badge variant="declined">
                          <XCircle className="h-3 w-3" />
                          Declined
                        </Badge>
                        <button
                          type="button"
                          disabled={busyId === req.id}
                          onClick={() => handleDecision(req.id, "accepted")}
                          className="text-[11px] text-stone-400 hover:text-stone-700 underline"
                        >
                          Change to Accept
                        </button>
                      </div>
                    )}
                  </div>
                </div>

                {/* Custom Chat Filter Note if active */}
                {req.agent_custom_note && (
                  <div className="rounded border border-stone-200 bg-stone-50 px-3 py-2 text-xs text-stone-700">
                    <span className="font-medium text-stone-900">Agent Filter Note: </span>
                    {req.agent_custom_note}
                  </div>
                )}

                {/* Your Agent's Compatibility Explanation */}
                <div className="rounded-md border border-stone-200/90 bg-[#FAF9F6] p-3.5 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-stone-500">
                      Why your agent recommends meeting {req.sender_name}
                    </span>
                    <span className="font-mono text-[11px] text-stone-400">
                      {req.compatibility_status === "provisional"
                        ? "assessing now…"
                        : `evaluated by ${req.recipient_agent_handle}`}
                    </span>
                  </div>
                  <p className="text-[13px] text-stone-800 leading-relaxed">
                    {req.compatibility_explanation}
                  </p>

                  {/* Breakdown Tags */}
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {breakdown.shared_interests?.map((item) => (
                      <span
                        key={`int-${item}`}
                        className="rounded bg-white border border-stone-200/80 px-2 py-0.5 text-[11px] text-stone-600"
                      >
                        Shared: {item}
                      </span>
                    ))}
                    {breakdown.complementary_skills?.map((item) => (
                      <span
                        key={`skill-${item}`}
                        className="rounded bg-white border border-stone-200/80 px-2 py-0.5 text-[11px] text-stone-600"
                      >
                        Complementary: {item}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Why Sender's Agent Selected You */}
                <div className="space-y-1 px-0.5">
                  <div className="text-[11px] font-medium text-stone-400 uppercase tracking-wider">
                    Why {req.sender_agent_handle} reached out
                  </div>
                  <p className="text-xs text-stone-600 leading-relaxed">
                    {req.sender_reason}
                  </p>
                </div>

                {/* Footer & expandable shared summary */}
                <div className="flex items-center justify-between border-t border-stone-100 pt-2.5 text-[11px] text-stone-400">
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3 w-3" />
                    Received{" "}
                    {new Date(req.created_at).toLocaleString([], {
                      month: "short",
                      day: "numeric",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </span>
                  <button
                    type="button"
                    onClick={() => setExpandedId(isExpanded ? null : req.id)}
                    className="inline-flex items-center gap-1 text-xs font-medium text-stone-700 hover:text-stone-950"
                  >
                    {isExpanded ? (
                      <>
                        Hide what {req.sender_name} shared{" "}
                        <ChevronUp className="h-3.5 w-3.5" />
                      </>
                    ) : (
                      <>
                        See what {req.sender_name} shared{" "}
                        <ChevronDown className="h-3.5 w-3.5" />
                      </>
                    )}
                  </button>
                </div>

                {isExpanded && (
                  <div className="rounded-md border border-stone-200 bg-stone-50/70 p-4">
                    <div className="mb-2 text-[11px] font-medium uppercase tracking-wider text-stone-500">
                      What {req.sender_name} shared via {req.sender_agent_handle}
                    </div>
                    <ProfileSummaryView summary={req.sender_profile_summary} compact />
                  </div>
                )}

                {req.status === "accepted" && req.counterparty_contact && (
                  <div className="rounded-md border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-xs text-emerald-900">
                    <span className="font-medium">Connected — reach out: </span>
                    <span className="font-mono">{req.counterparty_contact}</span>
                  </div>
                )}

                <div className="flex items-center justify-end gap-3 pt-1">
                  <button
                    type="button"
                    onClick={() => onReport(req.sender_id, req.sender_name)}
                    className="text-[11px] text-stone-400 hover:text-rose-700 underline-offset-2 hover:underline"
                  >
                    Report
                  </button>
                  <button
                    type="button"
                    onClick={() => onBlock(req.sender_id, req.sender_name)}
                    className="text-[11px] text-stone-400 hover:text-stone-900 underline-offset-2 hover:underline"
                  >
                    Block {req.sender_name}
                  </button>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {hasMore && (
        <div className="flex justify-center pt-1">
          <Button variant="outline" size="sm" onClick={onLoadMore} disabled={loadingMore}>
            {loadingMore ? "Loading..." : "Load older requests"}
          </Button>
        </div>
      )}
    </div>
  );
}
