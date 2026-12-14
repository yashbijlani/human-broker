import React, { useEffect } from "react";
import { X } from "lucide-react";
import { Avatar } from "@/components/Avatar";
import { type SharedProfileSummary } from "@/lib/api";

interface PersonProfileModalProps {
  open: boolean;
  onClose: () => void;
  name: string;
  userId?: string;
  avatarVersion?: number;
  summary?: SharedProfileSummary | null;
  reason?: string;
  isSynthetic?: boolean;
}

export function DemoProfileChip() {
  return (
    <span
      title="Demo profile — nobody is reading this"
      className="inline-flex shrink-0 items-center rounded-full bg-amber-100 px-1.5 py-px text-[10px] font-medium text-amber-800 ring-1 ring-inset ring-amber-200 dark:bg-amber-900/40 dark:text-amber-200 dark:ring-amber-800"
    >
      Demo profile
    </span>
  );
}

export function TagPill({ label }: { label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-stone-300 bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-800 dark:border-stone-600 dark:bg-stone-800 dark:text-stone-100">
      <span className="h-1.5 w-1.5 rounded-full bg-stone-500 dark:bg-stone-300" />
      {label}
    </span>
  );
}

export function PersonProfileModal({
  open,
  onClose,
  name,
  userId,
  avatarVersion = 0,
  summary,
  reason,
  isSynthetic,
}: PersonProfileModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  // The modal shows the short public description only. The person's full
  // profile stays on the server; sections are never rendered for others.
  const shortDescription = reason || summary?.summary || "";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px] dark:bg-black/70"
      onClick={onClose}
      role="presentation"
    >
      <div
        className="flex max-h-[85vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xl"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={`About ${name}`}
      >
        <div className="flex items-start justify-between gap-3 border-b border-stone-100 px-5 py-4">
          <div className="flex min-w-0 items-start gap-3">
            <Avatar
              name={name}
              userId={userId}
              version={avatarVersion}
              className="h-10 w-10 text-[13px]"
            />
            <div className="min-w-0">
              <h2 className="flex flex-wrap items-center gap-x-2 text-[15px] font-semibold text-stone-900">
                <span className="truncate">{name}</span>
                {isSynthetic && <DemoProfileChip />}
              </h2>
              <p className="mt-0.5 truncate text-[12.5px] text-stone-500">
                {`${name.split(" ")[0]}'s agent`}
              </p>
              {(summary?.gender || summary?.location) && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {summary.gender && (
                    <TagPill label={summary.gender.charAt(0).toUpperCase() + summary.gender.slice(1)} />
                  )}
                  {summary.location && <TagPill label={summary.location} />}
                </div>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-md p-1 text-stone-400 transition-colors hover:bg-stone-100 hover:text-stone-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="overflow-y-auto px-5 py-4">
          {summary?.headline && (
            <p className="text-[13px] italic text-stone-500">{summary.headline}</p>
          )}
          {shortDescription ? (
            <p
              className={`text-[13.5px] leading-relaxed text-stone-800 ${
                summary?.headline ? "mt-2" : ""
              }`}
            >
              {shortDescription}
            </p>
          ) : (
            <p className="text-[13.5px] leading-relaxed text-stone-500">
              {name} hasn&apos;t shared a description yet.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
