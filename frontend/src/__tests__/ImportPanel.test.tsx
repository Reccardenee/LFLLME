import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ImportPanel from "../components/ImportPanel";

describe("ImportPanel", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders file input and button", () => {
    render(<ImportPanel projectId="p1" />);
    expect(screen.getByTestId("import-file")).toBeDefined();
    expect(screen.getByTestId("import-btn")).toBeDefined();
    expect(screen.getByRole("button", { name: "Import" })).toBeDefined();
  });

  it("shows error when no file selected", async () => {
    render(<ImportPanel projectId="p1" />);
    fireEvent.click(screen.getByTestId("import-btn"));
    await waitFor(() => expect(screen.getByTestId("import-status")).toBeDefined());
    expect(screen.getByText(/Select a file/)).toBeDefined();
  });

  it("imports JSON and shows success", async () => {
    const mockJson = { documents: [{ id: "d1", type: "chapter", title: "Ch" }], entities: [], facts: [] };
    const file = new File([JSON.stringify(mockJson)], "export.json", { type: "application/json" });
    // Mock File.text
    file.text = async () => JSON.stringify(mockJson);

    global.fetch = vi.fn(async () => ({
      ok: true,
      json: async () => ({ created: { documents: 1, entities: 0, facts: 0 } }),
    } as unknown as Response));

    render(<ImportPanel projectId="p1" />);
    const input = screen.getByTestId("import-file") as HTMLInputElement;
    // Simulate file selection
    Object.defineProperty(input, "files", { value: [file] });
    fireEvent.change(input);
    fireEvent.click(screen.getByTestId("import-btn"));

    await waitFor(() => expect(screen.getByText(/Imported:/)).toBeDefined());
    expect(screen.getByText(/1 docs/)).toBeDefined();
  });

  it("shows error on invalid JSON", async () => {
    const file = new File(["not json"], "bad.json", { type: "application/json" });
    file.text = async () => "not json";
    render(<ImportPanel projectId="p1" />);
    const input = screen.getByTestId("import-file") as HTMLInputElement;
    Object.defineProperty(input, "files", { value: [file] });
    fireEvent.change(input);
    fireEvent.click(screen.getByTestId("import-btn"));
    await waitFor(() => expect(screen.getByText(/Error:/)).toBeDefined());
  });
});
