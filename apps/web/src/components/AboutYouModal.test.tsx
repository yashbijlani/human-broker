import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ProfileSummary } from "@/lib/api";
import { AboutYouModal } from "./AboutYouModal";

const mockApi = vi.hoisted(() => ({ resetProfile: vi.fn() }));

vi.mock("@/lib/api", () => ({ api: mockApi }));

vi.mock("@/components/ui/dialog", () => ({
  DialogShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

vi.mock("@/components/ProfileSummaryView", () => ({
  ProfileSummaryView: () => <div>profile summary</div>,
}));

const summary = { display_name: "Yash Bijlani" } as unknown as ProfileSummary;

beforeEach(() => {
  vi.resetAllMocks();
});

describe("AboutYouModal", () => {
  it("no longer shows the Who sees what controls", () => {
    render(<AboutYouModal open summary={summary} onClose={vi.fn()} />);
    expect(screen.getByText("What your agent knows")).toBeInTheDocument();
    expect(screen.queryByText(/Who sees what/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Share .* with other agents/)).not.toBeInTheDocument();
  });

  it("reset needs confirmation, then calls api.resetProfile and onReset", async () => {
    const user = userEvent.setup();
    const response = {
      profile_summary: summary,
      profile_approved: false,
      profile_version: 2,
    };
    mockApi.resetProfile.mockResolvedValue(response);
    const onReset = vi.fn();
    render(<AboutYouModal open summary={summary} onClose={vi.fn()} onReset={onReset} />);

    await user.click(screen.getByRole("button", { name: /Reset my agent's memory/i }));
    expect(screen.getByText(/cannot be undone/i)).toBeInTheDocument();
    expect(mockApi.resetProfile).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Reset everything/i }));
    await waitFor(() => expect(mockApi.resetProfile).toHaveBeenCalledTimes(1));
    expect(onReset).toHaveBeenCalledWith(response);
  });

  it("cancel closes the confirmation without resetting", async () => {
    const user = userEvent.setup();
    render(<AboutYouModal open summary={summary} onClose={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: /Reset my agent's memory/i }));
    await user.click(screen.getByRole("button", { name: /Cancel/i }));

    expect(mockApi.resetProfile).not.toHaveBeenCalled();
    expect(screen.queryByText(/cannot be undone/i)).not.toBeInTheDocument();
  });
  it("hides the footer hint when there is nothing to show", () => {
    render(<AboutYouModal open summary={summary} onClose={vi.fn()} />);
    expect(screen.queryByText(/To change any of this/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Start from a blank slate/)).not.toBeInTheDocument();
  });

  it("shows the footer hint when the profile has sections", () => {
    const withSections = {
      display_name: "Yash Bijlani",
      sections: [{ title: "Summary", items: ["Systems engineer"] }],
    } as unknown as ProfileSummary;
    render(<AboutYouModal open summary={withSections} onClose={vi.fn()} />);
    expect(screen.getByText(/To change any of this/)).toBeInTheDocument();
    expect(screen.queryByText(/Start from a blank slate/)).not.toBeInTheDocument();
  });

});

describe("AboutYouModal header text", () => {
  it("shows no subtitle, no reset heading, and keeps the reset button", () => {
    render(<AboutYouModal open summary={summary} onClose={vi.fn()} />);
    expect(screen.queryByText(/updated through your conversations/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Reset what your agent knows/)).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Reset my agent's memory/i }),
    ).toBeInTheDocument();
  });
});
