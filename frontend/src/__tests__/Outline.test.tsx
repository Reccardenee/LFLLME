import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import Outline from "../components/Outline";

const DOCS = [
  { id: "ch1", title: "Chapter 1 — The Letter", type: "chapter", parent_id: null, position: 0 },
  { id: "sc1", title: "Scene 1 — Kitchen", type: "scene", parent_id: "ch1", position: 0 },
  { id: "sc2", title: "Scene 2 — Garden", type: "scene", parent_id: "ch1", position: 1 },
  { id: "p1", title: null, type: "paragraph", parent_id: "sc1", position: 0 },
  { id: "p2", title: null, type: "paragraph", parent_id: "sc1", position: 1 },
  { id: "p3", title: null, type: "paragraph", parent_id: "sc2", position: 0 },
];

describe("Outline", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    global.fetch = vi.fn(async () => ({
      ok: true,
      json: async () => DOCS,
    } as unknown as Response));
  });

  it("renders chapters and scenes but hides paragraph index docs", async () => {
    render(<Outline projectId="p1" selectedId={null} onSelect={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("Chapter 1 — The Letter")).toBeDefined());
    expect(screen.getByText("Scene 1 — Kitchen")).toBeDefined();
    expect(screen.getByText("Scene 2 — Garden")).toBeDefined();
    expect(screen.queryByText("paragraph")).toBeNull();
  });

  it("shows section count plus indexed passage badge", async () => {
    render(<Outline projectId="p1" selectedId={null} onSelect={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/3 sections/)).toBeDefined());
    expect(screen.getByText(/3 passages indexed/)).toBeDefined();
  });

  it("calls onSelect when chapter clicked", async () => {
    const onSelect = vi.fn();
    render(<Outline projectId="p1" selectedId={null} onSelect={onSelect} />);
    await waitFor(() => expect(screen.getByText("Chapter 1 — The Letter")).toBeDefined());
    fireEvent.click(screen.getByText("Chapter 1 — The Letter"));
    expect(onSelect).toHaveBeenCalledWith("ch1");
    fireEvent.click(screen.getByText("Scene 1 — Kitchen"));
    expect(onSelect).toHaveBeenCalledWith("sc1");
  });
});
