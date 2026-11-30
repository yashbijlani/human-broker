import React, { useEffect, useState } from "react";
import { CheckCircle2, Edit3, Eye, FileText, History, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { api, type ProfileData } from "@/lib/api";
import { redactMarkdown } from "@/lib/markdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { MarkdownView } from "@/components/ui/markdown-view";

interface ProfileWikiModalProps {
  open: boolean;
  onClose: () => void;
  profile: ProfileData | null;
  pendingOutreachId?: string;
  onProfileUpdated: (updated: ProfileData, dispatchedCount?: number) => void;
}

export function ProfileWikiModal({
  open,
  onClose,
  profile,
  pendingOutreachId,
  onProfileUpdated,
}: ProfileWikiModalProps) {
  const [tab, setTab] = useState<"preview" | "edit" | "sharing" | "log">("preview");
  const [markdown, setMarkdown] = useState("");
  const [hiddenSections, setHiddenSections] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (profile) {
      setMarkdown(profile.profile_markdown);
      setHiddenSections(profile.hidden_sections ?? []);
    }
  }, [profile]);

  if (!open || !profile) return null;

  const toggleSection = (heading: string) => {
    setHiddenSections((prev) =>
      prev.some((h) => h.toLowerCase() === heading.toLowerCase())
        ? prev.filter((h) => h.toLowerCase() !== heading.toLowerCase())
        : [...prev, heading]
    );
  };

  const handleSaveOnly = async () => {
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateProfile(
        markdown,
        profile.headline,
        undefined,
        hiddenSections
      );
      onProfileUpdated(updated, 0);
      setTab("preview");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile.md");
    } finally {
      setSaving(false);
    }
  };

  const handleApproveAndDispatch = async () => {
    setSaving(true);
    setError(null);
    try {
      await api.updateProfile(markdown, profile.headline, undefined, hiddenSections);
      const res = await api.approveProfile(markdown, pendingOutreachId);
      const freshProfile = await api.getProfile();
      onProfileUpdated(freshProfile, res.dispatched_count);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to approve profile.md");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/40 backdrop-blur-[1px] p-4">
      <div className="w-full max-w-2xl max-h-[88vh] flex flex-col rounded-lg border border-stone-200 bg-white shadow-xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
          <div className="flex items-center gap-2.5">
            <FileText className="h-4 w-4 text-stone-700" />
            <div>
              <div className="flex items-center gap-2">
                <h2 className="font-mono text-xs font-semibold text-stone-900">
                  profile.md
                </h2>
                <Badge variant="outline" className="font-mono text-[10px]">
                  v{profile.version}
                </Badge>
                {profile.profile_approved ? (
                  <Badge variant="accepted">
                    <CheckCircle2 className="h-3 w-3" />
                    Approved for agent sharing
                  </Badge>
                ) : (
                  <Badge variant="pending">
                    <ShieldAlert className="h-3 w-3" />
                    Review required before first outgoing request
                  </Badge>
                )}
              </div>
              <p className="text-[11px] text-stone-500 mt-0.5">
                Persistent LLM Wiki knowledge base — shared with other agents when your agent initiates introduction requests.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-stone-400 hover:bg-stone-200/60 hover:text-stone-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Sub-nav */}
        <div className="flex items-center justify-between border-b border-stone-100 px-5 py-2 bg-white">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setTab("preview")}
              className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium ${
                tab === "preview"
                  ? "bg-stone-900 text-stone-50"
                  : "text-stone-600 hover:bg-stone-100"
              }`}
            >
              <Eye className="h-3 w-3" />
              Rendered Wiki
            </button>
            <button
              type="button"
              onClick={() => setTab("edit")}
              className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium ${
                tab === "edit"
                  ? "bg-stone-900 text-stone-50"
                  : "text-stone-600 hover:bg-stone-100"
              }`}
            >
              <Edit3 className="h-3 w-3" />
              Edit Markdown
            </button>
            <button
              type="button"
              onClick={() => setTab("sharing")}
              className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium ${
                tab === "sharing"
                  ? "bg-stone-900 text-stone-50"
                  : "text-stone-600 hover:bg-stone-100"
              }`}
            >
              <ShieldCheck className="h-3 w-3" />
              Sharing
            </button>
            <button
              type="button"
              onClick={() => setTab("log")}
              className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium ${
                tab === "log"
                  ? "bg-stone-900 text-stone-50"
                  : "text-stone-600 hover:bg-stone-100"
              }`}
            >
              <History className="h-3 w-3" />
              Wiki Log (log.md)
            </button>
          </div>
        </div>

        {error && (
          <div className="mx-5 mt-3 rounded bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-800">
            {error}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5">
          {tab === "preview" && (
            <div className="rounded-md border border-stone-200/80 bg-[#FAF9F6] p-4">
              <MarkdownView content={markdown} />
            </div>
          )}

          {tab === "edit" && (
            <div className="space-y-2">
              <p className="text-xs text-stone-500">
                You or your agent can edit <code className="font-mono">profile.md</code> directly. This exact Markdown is shared with recipient agents when your agent sends introduction requests.
              </p>
              <Textarea
                value={markdown}
                onChange={(e) => setMarkdown(e.target.value)}
                className="min-h-[340px] font-mono text-xs leading-relaxed"
              />
            </div>
          )}

          {tab === "sharing" && (
            <div className="space-y-3">
              <p className="text-xs text-stone-500">
                Choose what recipient agents can read. Hidden sections are removed before your
                profile is shared — they stay in your copy and your agent still uses them.
              </p>
              <div className="space-y-1.5">
                {(profile.available_sections ?? []).map((heading) => {
                  const hidden = hiddenSections.some(
                    (h) => h.toLowerCase() === heading.toLowerCase()
                  );
                  return (
                    <label
                      key={heading}
                      className="flex items-center justify-between gap-3 rounded border border-stone-200 bg-white px-3 py-2 text-xs"
                    >
                      <span className={hidden ? "text-stone-400 line-through" : "text-stone-800"}>
                        {heading}
                      </span>
                      <input
                        type="checkbox"
                        checked={!hidden}
                        onChange={() => toggleSection(heading)}
                        className="h-3.5 w-3.5 accent-stone-900"
                        aria-label={`Share ${heading}`}
                      />
                    </label>
                  );
                })}
                {(profile.available_sections ?? []).length === 0 && (
                  <p className="text-xs text-stone-400">
                    Add headings to your profile to control what is shared.
                  </p>
                )}
              </div>
              <div>
                <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-stone-500">
                  Exactly what recipients see
                </div>
                <div className="rounded-md border border-stone-200 bg-[#FAF9F6] p-4">
                  <MarkdownView content={redactMarkdown(markdown, hiddenSections)} />
                </div>
              </div>
            </div>
          )}

          {tab === "log" && (
            <div className="space-y-2">
              <p className="text-xs text-stone-500">
                Chronological append-only log (<code className="font-mono">log.md</code>) tracking your agent&apos;s wiki operations (ingest, query, edit, approve).
              </p>
              <pre className="rounded-md border border-stone-200 bg-stone-950 text-stone-200 p-4 font-mono text-xs overflow-x-auto whitespace-pre-wrap leading-relaxed">
                {profile.wiki_log || "No log entries yet."}
              </pre>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-stone-200 px-5 py-3 bg-stone-50">
          <div className="text-[11px] text-stone-500">
            {profile.profile_approved
              ? "Shared with recipient agents when you initiate requests."
              : "Approval required before your agent sends your first outgoing request."}
          </div>
          <div className="flex items-center gap-2">
            {tab === "edit" && (
              <Button variant="outline" onClick={handleSaveOnly} disabled={saving}>
                {saving ? "Saving..." : "Save Changes"}
              </Button>
            )}
            {(!profile.profile_approved || pendingOutreachId) ? (
              <Button variant="success" onClick={handleApproveAndDispatch} disabled={saving}>
                <CheckCircle2 className="h-3.5 w-3.5" />
                {saving
                  ? "Approving..."
                  : pendingOutreachId
                    ? "Approve profile.md & Send Introduction Requests"
                    : "Approve profile.md for Sharing"}
              </Button>
            ) : (
              <Button variant="secondary" onClick={onClose}>
                Done
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
