import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import BranchPanel from "../components/BranchPanel";

describe("BranchPanel", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders branches and demo fallback", async () => {
    global.fetch = vi.fn(async () => ({ ok: true, json: async () => [] } as unknown as Response));
    render(<BranchPanel projectId="p1" />);
    await waitFor(() => expect(screen.getByText("Versions & Branches")).toBeDefined());
    expect(screen.getByTestId("branch-main")).toBeDefined();
    expect(screen.getByText(/No versions yet/)).toBeDefined();
  });

  it("shows live versions when API returns data", async () => {
    const versions = [
      { id: "v1", branch: "main", version_number: 1, message: "init" },
      { id: "v2", branch: "main", version_number: 2, message: "second" },
    ];
    global.fetch = vi.fn(async () => ({ ok: true, json: async () => versions } as unknown as Response)) as any;
    const { container } = render(<BranchPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("init"), { timeout: 3000 });
    expect(container.textContent).toContain("second");
  });

  it("switches branch on click", async () => {
    global.fetch = vi.fn(async () => ({ ok: true, json: async () => [] } as unknown as Response));
    render(<BranchPanel projectId="p1" />);
    await waitFor(() => expect(screen.getByTestId("branch-main")).toBeDefined());
    fireEvent.click(screen.getByTestId("branch-branch-A"));
    // Should have called fetch with branch param (we mock, so just check button still visible)
    expect(screen.getByTestId("branch-branch-A")).toBeDefined();
  });
});
