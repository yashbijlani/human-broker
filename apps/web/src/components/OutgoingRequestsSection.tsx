import React, { useState } from "react";
import { ArrowUpRight, Send } from "lucide-react";
import { Avatar } from "@/components/Avatar";
import { type IntroductionRequestItem } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { DemoProfileChip, PersonProfileModal } from "@/components/PersonProfileModal";
import { ProfileHover } from "@/components/ProfileHover";

interface OutgoingRequestsSectionProps {
  requests: IntroductionRequestItem[];
  totalCount: number;
  loading: boolean;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onGoToChat: () => void;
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
  totalCount,
  loading,
  hasMore,
  loadingMore,
  onLoadMore,
  onGoToChat,
}: OutgoingRequestsSectionProps) {
  const [profileRequest, setProfileRequest] =
    useState<IntroductionRequestItem | null>(null);

  // A refresh with rows already on screen must not blank the tab back to a spinner.
  if (loading && requests.length === 0) {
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
        </div>
        {totalCount > 0 && (
          <span className="shrink-0 text-[13px] text-stone-500">
            {totalCount} sent
          </span>
        )}
      </div>

      {requests.length === 0 ? (
        <div className="rounded-2xl border border-stone-200/80 bg-white px-6 py-16 text-center">
          <Send className="mx-auto h-6 w-6 text-stone-400" />
          <h3 className="mt-3 text-[15px] font-medium text-stone-900">
            You haven&apos;t reached out to anyone yet
          </h3>
          <p className="mx-auto mt-1 max-w-sm text-[13px] leading-relaxed text-stone-500">
            Tell your agent who you&apos;re hoping to meet. It will find people
            and bring them back to the chat for your approval first.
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
          {requests.map((req) => (
            <article
              key={req.id}
              data-testid="outgoing-request-card"
              className="rounded-2xl border border-stone-200/80 bg-white p-5 transition-colors hover:border-stone-300/90"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <ProfileHover
                  name={req.recipient_name}
                  userId={req.recipient_id}
                  avatarVersion={req.recipient_avatar_version}
                  summary={req.recipient_profile_summary}
                  isSynthetic={req.recipient_is_synthetic}
                >
                <div className="flex min-w-0 flex-1 items-start gap-3.5">
                  <button
                    type="button"
                    onClick={() => setProfileRequest(req)}
                    aria-label={`View ${req.recipient_name}'s profile`}
                    className="shrink-0 cursor-pointer rounded-full transition-transform hover:scale-105"
                  >
                    <Avatar
                      name={req.recipient_name}
                      userId={req.recipient_id}
                      version={req.recipient_avatar_version}
                      className="h-10 w-10 text-[13px]"
                    />
                  </button>
                  <div className="min-w-0">
                    <h3 className="text-[15px] font-semibold text-stone-900">
                      <button
                        type="button"
                        onClick={() => setProfileRequest(req)}
                        className="text-left underline-offset-2 hover:underline hover:decoration-stone-400"
                      >
                        {req.recipient_name}
                      </button>
                      {req.recipient_is_synthetic && <DemoProfileChip />}
                    </h3>
                    <p className="mt-0.5 text-[13px] text-stone-500">
                      You asked for{" "}
                      <span className="text-stone-700">
                        &ldquo;{req.search_intent}&rdquo;
                      </span>
                    </p>
                  </div>
                </div>
                </ProfileHover>

                <span
                  className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-1 text-[11.5px] font-medium ring-1 ring-inset ${
                    statusStyles[req.status]
                  }`}
                >
                  {statusLabels[req.status]}
                </span>
              </div>

              {req.status === "accepted" && req.counterparty_contact && (
                <div className="mt-3 rounded-xl border border-emerald-200/80 bg-emerald-50/60 px-3.5 py-2.5 text-[13px] text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-200">
                  <span className="text-emerald-700 dark:text-emerald-300">
                    {firstName(req.recipient_name)} said yes — reach them at{" "}
                  </span>
                  <span className="font-medium">
                    {req.counterparty_contact}
                  </span>
                </div>
              )}

              {req.responded_at && (
                <div className="mt-4 flex items-center justify-between gap-3 border-t border-stone-100 pt-3 text-[12px] text-stone-400">
                  <span>Replied {formatWhen(req.responded_at)}</span>
                </div>
              )}
            </article>
          ))}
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
        name={profileRequest?.recipient_name ?? ""}
        userId={profileRequest?.recipient_id}
        avatarVersion={profileRequest?.recipient_avatar_version}
        summary={profileRequest?.recipient_profile_summary}
        isSynthetic={profileRequest?.recipient_is_synthetic}
        reason={profileRequest?.sender_reason}
      />
    </div>
  );
}
