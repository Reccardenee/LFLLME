import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import GenerationModal from "../components/GenerationModal";
import { commitGenerationRun } from "../api";

vi.mock("../api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api")>(),
  commitGenerationRun: vi.fn(),
}));

const result = {
  run_id: "run-abc",
  target: { id: "scene-1", title: "Kitchen", currentText: "Marco noticed the sealed letter." },
  draft: "Marco noticed the torn letter.",
  accepted: true,
  proposed_events: [
    { type: "relationship.trust_changed", entity: "Marco", after: 0.5, reason: "Marco read the letter about Maria" },
  ],
};

describe("Draft review", () => {
  it("does not render when closed", () => {
    const { container } = render(<GenerationModal isOpen={false} onClose={() => {}} result={null} loading={false} step="queued" />);
    expect(container.innerHTML).toBe("");
  });

  it("reports the observed writing status", () => {
    render(<GenerationModal isOpen onClose={() => {}} result={null} loading step="writing" />);
    expect(screen.getByRole("dialog", { name: "Draft review" })).toBeDefined();
    expect(screen.getByRole("status").textContent).toContain("The writing engine is working");
  });

  it("highlights draft changes and asks for explicit canon selection", async () => {
    vi.mocked(commitGenerationRun).mockResolvedValue({ id: "run-abc" } as Awaited<ReturnType<typeof commitGenerationRun>>);
    render(<GenerationModal isOpen onClose={() => {}} result={result} loading={false} step="done" />);
    expect(screen.getByLabelText("Scene text changes").querySelector("del")?.textContent).toBe("sealed");
    expect(screen.getByLabelText("Scene text changes").querySelector("ins")?.textContent).toBe("torn");
    expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Replace scene" }));
    await waitFor(() => expect(commitGenerationRun).toHaveBeenCalledWith("run-abc", {
      force: false, selectedEventIndexes: [], applyDraft: true, allowFlagged: false,
    }));
  });

  it("requires review acknowledgement before applying a flagged draft", () => {
    render(<GenerationModal isOpen onClose={() => {}} result={{ ...result, accepted: false, draft_status: "revision_required" }} loading={false} step="done" />);
    const apply = screen.getByRole("button", { name: "Replace scene" }) as HTMLButtonElement;
    expect(apply.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText("I reviewed the flags and want to apply this draft."));
    expect(apply.disabled).toBe(false);
  });
});
