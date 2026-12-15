import React, { useEffect, useState } from "react";
import { Eye, X } from "lucide-react";
import { api, type ProfileSummary } from "@/lib/api";
import { ProfileSummaryView } from "@/components/ProfileSummaryView";
import { DialogShell } from "@/components/ui/dialog";

interface AboutYouModalProps {
  open: boolean;
  summary: ProfileSummary | null;
  onClose: () => void;
}

export function AboutYouModal({ open, summary, onClose }: AboutYouModalProps) {
  const [titles, setTitles] = useState<string[]>([]);
  const [hidden, setHidden] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    api
      .getProfile()
      .then((p) => {
        if (!alive) return;
        setTitles(p.section_titles ?? []);
        setHidden(p.hidden_sections ?? []);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [open]);

  if (!open || !summary) return null;

  const toggleSection = async (title: string) => {
    const next = hidden.includes(title)
      ? hidden.filter((h) => h !== title)
      : [...hidden, title];
    setHidden(next);
    setSaving(true);
    try {
      const updated = await api.updateVisibility(next);
      setHidden(updated.hidden_sections ?? next);
    } catch {
      setHidden(hidden);
    } finally {
      setSaving(false);
    }
  };

  return (
    <DialogShell labelledBy="about-you-title" onClose={onClose}>
        <div className="flex items-start justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
          <div className="flex items-center gap-2.5">
            <Eye className="h-4 w-4 text-stone-700" />
            <div>
              <div className="flex items-center gap-2">
                <h2 id="about-you-title" className="text-sm font-semibold text-stone-900">What your agent knows</h2>
              </div>
              <p className="text-[11px] text-stone-500 mt-0.5">
                {summary.display_name} · updated through your conversations
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded p-1 text-stone-400 hover:bg-stone-200/60 hover:text-stone-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5">
          <div className="rounded-md border border-stone-200 bg-stone-50 p-4">
            <ProfileSummaryView summary={summary} />
          </div>
          {titles.length > 0 && (
            <div className="mt-4 rounded-md border border-stone-200 bg-stone-50 p-4">
              <div className="text-xs font-medium text-stone-900">Who sees what</div>
              <p className="mt-1 text-[11px] leading-relaxed text-stone-500">
                Hidden sections stay in your profile for you and your agent, but other
                agents never see them. You can also say "hide my goals" in chat.
              </p>
              <div className="mt-3 space-y-2">
                {titles.map((title) => (
                  <label
                    key={title}
                    className="flex items-center justify-between gap-3 text-xs text-stone-700"
                  >
                    <span>{title}</span>
                    <span className="flex items-center gap-2">
                      <span className="text-[11px] text-stone-500">
                        {hidden.includes(title) ? "Hidden from other agents" : "Visible"}
                      </span>
                      <input
                        type="checkbox"
                        checked={!hidden.includes(title)}
                        disabled={saving}
                        aria-label={`Share ${title} with other agents`}
                        onChange={() => void toggleSection(title)}
                        className="h-4 w-4 accent-stone-900"
                      />
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
          <p className="mt-3 text-[11px] leading-relaxed text-stone-500">
            To change any of this, just tell your agent in chat — it updates what it knows
            from the conversation.
          </p>
        </div>

    </DialogShell>
  );
}
