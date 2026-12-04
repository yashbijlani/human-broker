import React from "react";
import { type ProfileSection, type SharedProfileSummary } from "@/lib/api";

export function ProfileSummaryView({
  summary,
  compact = false,
}: {
  summary: SharedProfileSummary | null | undefined;
  compact?: boolean;
}) {
  if (!summary) return null;
  const sections: ProfileSection[] = summary.sections ?? [];

  return (
    <div className={compact ? "space-y-2" : "space-y-3.5"}>
      {summary.headline && (
        <p className="text-[13px] italic text-stone-500">{summary.headline}</p>
      )}
      {summary.summary && (
        <p className="text-[13px] leading-relaxed text-stone-800">
          {summary.summary}
        </p>
      )}
      {sections.map((section) => (
        <div key={section.title}>
          <div className="mb-1 text-[12px] font-semibold text-stone-500">
            {section.title}
          </div>
          <ul className="list-disc space-y-1 pl-4 text-[13px] leading-relaxed text-stone-700 marker:text-stone-300">
            {section.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      ))}
      {sections.length === 0 && (
        <p className="text-xs text-stone-500">
          Nothing to show yet — tell your agent about yourself in chat.
        </p>
      )}
    </div>
  );
}
