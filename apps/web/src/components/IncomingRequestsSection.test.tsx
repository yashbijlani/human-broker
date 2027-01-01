import React from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { IntroductionRequestItem } from "@/lib/api";

vi.mock("@/components/ProfileHover", () => ({
  ProfileHover: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));
vi.mock("@/components/PersonProfileModal", () => ({
  DemoProfileChip: () => null,
  PersonProfileModal: () => null,
}));
vi.mock("@/components/Avatar", () => ({
  Avatar: () => <span aria-hidden="true" />,
}));

import { IncomingRequestsSection } from "./IncomingRequestsSection";

const request: IntroductionRequestItem = {
  id: "req-1",
  sender_id: "sender-1",
  recipient_id: "recipient-1",
  sender_name: "Maya",
  sender_is_synthetic: false,
  recipient_is_synthetic: false,
  sender_agent_handle: "maya-agent",
  sender_avatar_version: 0,
  recipient_name: "You",
  recipient_agent_handle: "you-agent",
  recipient_avatar_version: 0,
  sender_profile_summary: {
    display_name: "Maya",
    headline: "Designer",
    summary: "Designer in Berlin.",
    sections: [],
  },
  sender_reason: "Shared interest in calm interfaces.",
  sender_match_score: 88,
  compatibility_score: 91,
  compatibility_explanation: "You both care about local-first tools.",
  compatibility_status: "evaluated",
  status: "pending",
  responded_at: null,
  created_at: "2027-01-01T10:00:00Z",
};

describe("IncomingRequestsSection decline feedback", () => {
  it("asks for a one-tap reason before declining", async () => {
    const user = userEvent.setup();
    const onRespond = vi.fn().mockResolvedValue(undefined);
    render(
      <IncomingRequestsSection
        requests={[request]}
        totalCount={1}
        loading={false}
        hasMore={false}
        loadingMore={false}
        onLoadMore={() => undefined}
        onRespond={onRespond}
        onReport={() => undefined}
      />,
    );
    await user.click(screen.getByRole("button", { name: /No thanks/i }));
    expect(onRespond).not.toHaveBeenCalled();
    expect(screen.getByText(/What wasn't a fit/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Too far" }));
    expect(onRespond).toHaveBeenCalledWith("req-1", "declined", "too_far");
  });

  it("can cancel decline reason selection without responding", async () => {
    const user = userEvent.setup();
    const onRespond = vi.fn().mockResolvedValue(undefined);
    render(
      <IncomingRequestsSection
        requests={[request]}
        totalCount={1}
        loading={false}
        hasMore={false}
        loadingMore={false}
        onLoadMore={() => undefined}
        onRespond={onRespond}
        onReport={() => undefined}
      />,
    );
    await user.click(screen.getByRole("button", { name: /No thanks/i }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onRespond).not.toHaveBeenCalled();
    expect(screen.queryByText(/What wasn't a fit/i)).not.toBeInTheDocument();
  });
});
