import React, { useState } from "react";
import { Check } from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";

export const GOAL_OPTIONS: { id: string; label: string; plain: string }[] = [
  { id: "job", label: "Find a job", plain: "find a job" },
  { id: "hire", label: "Hire people", plain: "hire people" },
  { id: "cofounder", label: "Find a cofounder", plain: "find a cofounder" },
  { id: "people", label: "Meet people", plain: "meet people" },
  { id: "dating", label: "Dating", plain: "date" },
];

const ALL_GOALS = GOAL_OPTIONS.map((g) => g.id);

interface GoalsChecklistProps {
  initialGoals?: string[];
  /** Called after the picks are saved server-side. */
  onComplete?: (goals: string[]) => void | Promise<void>;
  submitLabel?: string;
  /** 'cards' = suggestion-grid style for the chat hero; 'chips' = pill row elsewhere. */
  variant?: "chips" | "cards";
}

export function GoalsChecklist({
  initialGoals = [],
  onComplete,
  submitLabel = "Continue",
  variant = "chips",
}: GoalsChecklistProps) {
  const [selected, setSelected] = useState<string[]>(
    initialGoals.filter((g) => ALL_GOALS.includes(g)),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const allSelected = ALL_GOALS.every((g) => selected.includes(g));

  const toggle = (id: string) => {
    setSelected((prev) =>
      prev.includes(id) ? prev.filter((g) => g !== id) : [...prev, id],
    );
  };

  const toggleAll = () => {
    setSelected(allSelected ? [] : [...ALL_GOALS]);
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const saved = await api.saveOnboardingGoals(selected);
      setSelected(saved.onboarding_goals);
      await onComplete?.(saved.onboarding_goals);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save — try again");
    } finally {
      setSaving(false);
    }
  };

  const chipClass = (active: boolean) =>
    variant === "cards"
      ? `rounded-xl border px-3.5 py-3 text-left text-xs leading-relaxed transition-colors ${
          active
            ? "border-stone-900 bg-stone-900 text-stone-50 dark:border-stone-100 dark:bg-stone-100 dark:text-stone-900"
            : "border-stone-200 bg-white text-stone-600 hover:border-stone-300 hover:bg-stone-50 dark:border-stone-500 dark:bg-stone-200 dark:text-stone-600 dark:hover:border-stone-400 dark:hover:bg-stone-300"
        }`
      : `inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
          active
            ? "border-stone-900 bg-stone-900 text-stone-50 dark:border-stone-100 dark:bg-stone-100 dark:text-stone-900"
            : "border-stone-300 bg-white text-stone-700 hover:border-stone-500 dark:border-stone-600 dark:bg-stone-200 dark:text-stone-800"
        }`;

  return (
    <div className="space-y-3">
      <div
        className={
          variant === "cards" ? "grid w-full gap-2 sm:grid-cols-2" : "flex flex-wrap gap-2"
        }
        role="group"
        aria-label="What are you looking for?"
      >
        {GOAL_OPTIONS.map((goal) => {
          const active = selected.includes(goal.id);
          return (
            <button
              key={goal.id}
              type="button"
              aria-pressed={active}
              onClick={() => toggle(goal.id)}
              className={chipClass(active)}
            >
              <span className="inline-flex items-center gap-1.5">
                {active && <Check className="h-3.5 w-3.5" />}
                {goal.label}
              </span>
            </button>
          );
        })}
        <button
          type="button"
          aria-pressed={allSelected}
          onClick={toggleAll}
          className={chipClass(allSelected) + (variant === "cards" ? " sm:col-span-2" : "")}
        >
          <span className="inline-flex items-center gap-1.5">
            {allSelected && <Check className="h-3.5 w-3.5" />}
            Everything
          </span>
        </button>
      </div>
      {error && <p className="text-[11px] text-rose-600">{error}</p>}
      <div>
        <Button
          type="button"
          size="sm"
          disabled={selected.length === 0 || saving}
          onClick={() => void save()}
          className="bg-stone-900 text-stone-50 disabled:opacity-35 dark:bg-stone-900 dark:text-stone-100"
        >
          {saving ? "Saving…" : submitLabel}
        </Button>
      </div>
    </div>
  );
}

export function goalsPlainSentence(goals: string[]): string {
  const plains = GOAL_OPTIONS.filter((g) => goals.includes(g.id)).map((g) => g.plain);
  if (plains.length <= 1) return plains.join("");
  return `${plains.slice(0, -1).join(", ")} and ${plains[plains.length - 1]}`;
}
