import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApprovalCard } from "@/components/ApprovalCard";
import type { PendingOutreach, SharedProfileSummary } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {},
  avatarUrl: (id: string, version: number) => `/api/avatars/${id}?v=${version}`,
}));

const candidates: PendingOutreach["selected_candidates"] = [
  {
    recipient_user_id: "r1",
    recipient_name: "Grace Hopper",
    recipient_agent_handle: "grace",
    match_score: 0.92,
    sender_reason: "Loves compilers",
    evidence: ["Built COBOL"],
  },
  {
    recipient_user_id: "r2",
    recipient_name: "Alan Turing",
    recipient_agent_handle: "alan",
    match_score: 0.87,
    sender_reason: "Loves computation",
  },
];

const summary: SharedProfileSummary = {
  display_name: "Ada Lovelace",
  headline: "Engineer",
  summary: "Builds calm interfaces",
  sections: [{ title: "Skills", items: ["Rust"] }],
};

function renderCard(props: Partial<Parameters<typeof ApprovalCard>[0]> = {}) {
  const onApprove = vi.fn();
  const view = render(
    <ApprovalCard
      candidates={candidates}
      pendingId="p1"
      summary={summary}
      onApprove={onApprove}
      {...props}
    />,
  );
  return { onApprove, ...view };
}

beforeEach(() => {
  window.localStorage.clear();
});

describe("ApprovalCard", () => {
  it("renders pending outreach candidates and summary", () => {
    renderCard();

    expect(screen.getByText("Before this goes out")).toBeInTheDocument();
    expect(screen.getByText("Builds calm interfaces")).toBeInTheDocument();
    expect(screen.getByText("Grace Hopper")).toBeInTheDocument();
    expect(screen.getByText("Alan Turing")).toBeInTheDocument();
    expect(screen.getByText("Loves compilers")).toBeInTheDocument();
    expect(screen.getByText(/Built COBOL/)).toBeInTheDocument();

    expect(
      screen.getByRole("checkbox", { name: "Send to Grace Hopper" }),
    ).toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: "Send to Alan Turing" }),
    ).toBeChecked();
    expect(
      screen.getByRole("button", { name: "Send 2 introductions" }),
    ).toBeEnabled();
  });

  it("persists toggles, approves the selected recipients, and clears stored selection", async () => {
    const userEventLib = userEvent.setup();
    const { onApprove } = renderCard();

    await userEventLib.click(
      screen.getByRole("checkbox", { name: "Send to Alan Turing" }),
    );
    expect(
      screen.getByRole("checkbox", { name: "Send to Alan Turing" }),
    ).not.toBeChecked();
    expect(
      window.localStorage.getItem("hb-outreach-selection:p1"),
    ).toBe(JSON.stringify(["r1"]));

    const send = screen.getByRole("button", { name: "Send 1 introduction" });
    expect(send).toBeEnabled();
    await userEventLib.click(send);

    expect(onApprove).toHaveBeenCalledOnce();
    expect(onApprove).toHaveBeenCalledWith(["r1"]);
    expect(window.localStorage.getItem("hb-outreach-selection:p1")).toBeNull();
  });

  it("restores a saved selection on mount", () => {
    window.localStorage.setItem(
      "hb-outreach-selection:p2",
      JSON.stringify(["r2"]),
    );
    renderCard({ pendingId: "p2" });

    expect(
      screen.getByRole("checkbox", { name: "Send to Grace Hopper" }),
    ).not.toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: "Send to Alan Turing" }),
    ).toBeChecked();
    expect(
      screen.getByRole("button", { name: "Send 1 introduction" }),
    ).toBeEnabled();
  });

  it("treats a stored empty selection as unchecked and disables sending", () => {
    window.localStorage.setItem("hb-outreach-selection:p3", JSON.stringify([]));
    renderCard({ pendingId: "p3" });

    expect(
      screen.getByRole("checkbox", { name: "Send to Grace Hopper" }),
    ).not.toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: "Send to Alan Turing" }),
    ).not.toBeChecked();
    expect(
      screen.getByRole("button", { name: "Send 0 introductions" }),
    ).toBeDisabled();
  });

  it("hides summary and warning when the summary is already approved", () => {
    renderCard({ summaryApproved: true });

    expect(screen.queryByText("Before this goes out")).not.toBeInTheDocument();
    expect(screen.queryByText("Builds calm interfaces")).not.toBeInTheDocument();
    expect(screen.getByText("Grace Hopper")).toBeInTheDocument();
  });
});
