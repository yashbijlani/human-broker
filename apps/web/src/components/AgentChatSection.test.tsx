import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AgentChatSection } from "@/components/AgentChatSection";
import type { ChatMessageItem } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {},
  avatarUrl: (id: string, version: number) => `/api/avatars/${id}?v=${version}`,
}));

const messages: ChatMessageItem[] = [
  {
    id: "m1",
    role: "user",
    content: "Find me a designer",
    metadata: {},
    created_at: "2026-12-31T10:00:00Z",
  },
  {
    id: "m2",
    role: "assistant",
    content: "Hello from your agent",
    metadata: {},
    created_at: "2026-12-31T10:00:01Z",
  },
];

function renderChat(overrides: Partial<Parameters<typeof AgentChatSection>[0]> = {}) {
  const onSendMessage = vi.fn().mockResolvedValue(undefined);
  const onClearChat = vi.fn().mockResolvedValue(undefined);
  const onQuickApproveAndSend = vi.fn().mockResolvedValue(undefined);
  render(
    <AgentChatSection
      agentName="Ada's Agent"
      profileSummary={null}
      profileApproved={false}
      messages={[]}
      chatLoading={false}
      pendingOutreaches={[]}
      sending={false}
      onSendMessage={onSendMessage}
      onOpenAboutYou={vi.fn()}
      onClearChat={onClearChat}
      onQuickApproveAndSend={onQuickApproveAndSend}
      onNavigateTab={vi.fn()}
      {...overrides}
    />,
  );
  return { onSendMessage, onClearChat, onQuickApproveAndSend };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("AgentChatSection", () => {
  it("renders the empty hero and suggested prompts", () => {
    renderChat();

    expect(
      screen.getByRole("heading", { name: "Who should we look for?" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: "Find me a product designer or frontend architect interested in calm AI interfaces.",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();
  });

  it("hides the hero while chat history is loading", () => {
    renderChat({ chatLoading: true });

    expect(
      screen.queryByRole("heading", { name: "Who should we look for?" }),
    ).not.toBeInTheDocument();
    expect(screen.getByLabelText("Message your agent")).toBeInTheDocument();
  });

  it("renders loaded conversation messages", async () => {
    renderChat({ messages });

    expect(await screen.findByText("Find me a designer")).toBeInTheDocument();
    expect(await screen.findByText("Hello from your agent")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Who should we look for?" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Clear chat/ })).toBeInTheDocument();
  });

  it("sends the typed message through onSendMessage and clears the composer", async () => {
    const userEventLib = userEvent.setup();
    const { onSendMessage } = renderChat();

    const composer = screen.getByLabelText("Message your agent");
    const send = screen.getByRole("button", { name: "Send message" });
    expect(send).toBeDisabled();

    await userEventLib.type(composer, "Find me a designer");
    expect(send).toBeEnabled();
    await userEventLib.click(send);

    expect(onSendMessage).toHaveBeenCalledOnce();
    expect(onSendMessage).toHaveBeenCalledWith("Find me a designer");
    await waitFor(() => expect(composer).toHaveValue(""));
  });

  it("shows thinking state and disables sending while a reply is in flight", async () => {
    const userEventLib = userEvent.setup();
    const { onSendMessage } = renderChat({
      messages,
      sending: true,
      stage: "searching",
    });

    expect(screen.getByText("Looking through profiles…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();

    await userEventLib.type(
      screen.getByLabelText("Message your agent"),
      "Second message{Enter}",
    );
    expect(onSendMessage).not.toHaveBeenCalled();
  });
});
