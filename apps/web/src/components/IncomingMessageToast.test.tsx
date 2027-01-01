import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { IncomingMessageToast } from "@/components/IncomingMessageToast";

describe("IncomingMessageToast", () => {
  it("renders sender and preview and fires View", async () => {
    const onView = vi.fn();
    render(
      <IncomingMessageToast
        title="Maya"
        body="hello there"
        onView={onView}
        onDismiss={vi.fn()}
      />,
    );
    expect(screen.getByText("Maya")).toBeInTheDocument();
    expect(screen.getByText("hello there")).toBeInTheDocument();
    await userEvent.setup().click(
      screen.getByRole("button", { name: "View message" }),
    );
    expect(onView).toHaveBeenCalledTimes(1);
  });

  it("fires Dismiss", async () => {
    const onDismiss = vi.fn();
    render(
      <IncomingMessageToast
        title="Maya"
        body="hello there"
        onView={vi.fn()}
        onDismiss={onDismiss}
      />,
    );
    await userEvent.setup().click(
      screen.getByRole("button", { name: "Dismiss notification" }),
    );
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});
