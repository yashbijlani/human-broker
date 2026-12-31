import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AccountPage } from "@/components/AccountPage";
import type { SavedSearchItem, UserSummary } from "@/lib/api";

const mockApi = vi.hoisted(() => ({
  whoFoundMe: vi.fn(),
  listSavedSearches: vi.fn(),
  createSavedSearch: vi.fn(),
  updateSavedSearch: vi.fn(),
  deleteSavedSearch: vi.fn(),
  runSavedSearch: vi.fn(),
  updatePreferences: vi.fn(),
  saveOnboardingGoals: vi.fn(),
  getProfile: vi.fn(),
  updateVisibility: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api: mockApi,
  avatarUrl: (id: string, version: number) => `/api/avatars/${id}?v=${version}`,
}));

const user: UserSummary = {
  id: "u1",
  email: "ada@example.com",
  display_name: "Ada Lovelace",
  agent_name: "Ada's Agent",
  agent_handle: "ada_agent",
  is_demo: false,
  incoming_filter_instruction: null,
  profile_approved: true,
  profile_version: 1,
  headline: "Engineer",
  outgoing_count: 0,
  incoming_count: 0,
  incoming_pending_count: 0,
  onboarding_goals: [],
  plan: "free",
};

function savedSearch(overrides: Partial<SavedSearchItem> = {}): SavedSearchItem {
  return {
    id: "s1",
    name: "Berlin designers",
    query_text: "product designer in Berlin",
    intent_kind: "people",
    last_result_ids: [],
    last_run_at: null,
    alerts_enabled: true,
    last_alerted_at: null,
    created_at: null,
    ...overrides,
  };
}

function renderAccount(searches: SavedSearchItem[]) {
  mockApi.whoFoundMe.mockResolvedValue({ viewers: [] });
  mockApi.listSavedSearches.mockResolvedValue(searches);
  mockApi.getProfile.mockResolvedValue({
    section_titles: ["Summary", "Goals"],
    hidden_sections: ["Goals"],
  });
  mockApi.updateVisibility.mockResolvedValue({ hidden_sections: [] });
  return render(
    <AccountPage user={user} onSignOut={vi.fn()} onDeleted={vi.fn()} />,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  mockApi.getProfile.mockResolvedValue({ section_titles: [], hidden_sections: [] });
  mockApi.updateVisibility.mockResolvedValue({ hidden_sections: [] });
});

describe("AccountPage saved searches", () => {
  it("renders saved searches and the empty state", async () => {
    renderAccount([]);
    expect(await screen.findByText("No saved searches yet.")).toBeInTheDocument();

    vi.resetAllMocks();
    const item = savedSearch();
    renderAccount([item]);

    const row = (await screen.findByText(item.name)).closest("li")!;
    expect(within(row).getByText(item.query_text)).toBeInTheDocument();
    expect(
      within(row).getByRole("checkbox", { name: `Email alerts for ${item.name}` }),
    ).toBeChecked();
  });

  it("creates a saved search via api.createSavedSearch", async () => {
    const actor = userEvent.setup();
    const created = savedSearch({
      id: "s2",
      name: "Rust engineers",
      query_text: "rust engineers in Berlin",
    });
    renderAccount([]);
    await screen.findByText("No saved searches yet.");
    mockApi.createSavedSearch.mockResolvedValue(created);

    const input = screen.getByLabelText("Saved search query");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();

    await actor.type(input, created.query_text);
    expect(save).toBeEnabled();
    await actor.click(save);

    expect(mockApi.createSavedSearch).toHaveBeenCalledWith(created.query_text);
    expect(await screen.findByText(created.name)).toBeInTheDocument();
    expect(input).toHaveValue("");
  });

  it("toggles alerts via api.updateSavedSearch", async () => {
    const actor = userEvent.setup();
    const item = savedSearch();
    mockApi.updateSavedSearch.mockResolvedValue({ ...item, alerts_enabled: false });
    renderAccount([item]);

    const checkbox = await screen.findByRole("checkbox", {
      name: `Email alerts for ${item.name}`,
    });
    expect(checkbox).toBeChecked();
    await actor.click(checkbox);

    expect(mockApi.updateSavedSearch).toHaveBeenCalledWith(item.id, {
      alerts_enabled: false,
    });
    await waitFor(() => expect(checkbox).not.toBeChecked());
  });

  it("runs a saved search via api.runSavedSearch", async () => {
    const actor = userEvent.setup();
    const item = savedSearch();
    const updated = savedSearch({
      last_run_at: "2026-12-31T10:00:00Z",
      last_result_ids: ["c1", "c2"],
    });
    mockApi.whoFoundMe.mockResolvedValue({ viewers: [] });
    mockApi.listSavedSearches
      .mockResolvedValueOnce([item])
      .mockResolvedValueOnce([updated]);
    mockApi.runSavedSearch.mockResolvedValue({
      candidates: [{}, {}],
      new_matches: ["c1"],
    });
    render(
      <AccountPage user={user} onSignOut={vi.fn()} onDeleted={vi.fn()} />,
    );

    const row = (await screen.findByText(item.name)).closest("li")!;
    await actor.click(within(row).getByRole("button", { name: "Run" }));

    expect(mockApi.runSavedSearch).toHaveBeenCalledWith(item.id);
    expect(await screen.findByText(/2 matches for/)).toBeInTheDocument();
    expect(mockApi.listSavedSearches).toHaveBeenCalledTimes(2);
  });

  it("removes a saved search via api.deleteSavedSearch", async () => {
    const actor = userEvent.setup();
    const item = savedSearch();
    mockApi.deleteSavedSearch.mockResolvedValue({ deleted: true });
    renderAccount([item]);

    const row = (await screen.findByText(item.name)).closest("li")!;
    await actor.click(within(row).getByRole("button", { name: "Remove" }));

    expect(mockApi.deleteSavedSearch).toHaveBeenCalledWith(item.id);
    await waitFor(() => expect(screen.queryByText(item.name)).not.toBeInTheDocument());
    expect(screen.getByText("No saved searches yet.")).toBeInTheDocument();
  });
});

describe("Who sees what (Settings)", () => {
  it("renders visibility toggles and updates visibility on toggle", async () => {
    const user = userEvent.setup();
    renderAccount([]);
    expect(await screen.findByText("Who sees what")).toBeInTheDocument();
    const goalsSwitch = screen.getByRole("switch", {
      name: "Share Goals with other agents",
    });
    expect(goalsSwitch).toHaveAttribute("aria-checked", "false");
    await user.click(goalsSwitch);
    await waitFor(() => {
      expect(mockApi.updateVisibility).toHaveBeenCalledWith([]);
    });
  });
});
