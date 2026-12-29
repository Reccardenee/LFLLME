import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import Inspector from "../components/Inspector";

const MOCK_ENTITIES = [
  { id: "e1", name: "Marco", type: "character", profile: { role: "protagonist" } },
  { id: "e2", name: "Maria", type: "character", profile: { role: "antagonist" } },
];

const MOCK_FACTS = [
  { id: "f1", key: "age", value: 34, is_locked: true, status: "canonical" },
  { id: "f2", key: "distrusts", value: "Maria", is_locked: false, status: "proposed" },
];

const MOCK_STYLE = {
  profile: { pov: "close third", tense: "past", avg_sentence_length: 14 },
};

function mockInspectorApi(entities = MOCK_ENTITIES, facts = MOCK_FACTS, style: any = MOCK_STYLE) {
  global.fetch = vi.fn(async (url: unknown) => {
    const u = String(url);
    if (u.includes("/entities")) return { ok: true, json: async () => entities } as unknown as Response;
    if (u.includes("/facts/f1")) return { ok: true, json: async () => facts[0] } as unknown as Response;
    if (u.includes("/facts")) return { ok: true, json: async () => facts } as unknown as Response;
    if (u.includes("/styles")) return { ok: true, json: async () => style } as unknown as Response;
    if (u.includes("/relationships/graph")) return { ok: true, json: async () => ({ nodes: [], edges: [] }) } as unknown as Response;
    if (u.includes("/versions")) return { ok: true, json: async () => [] } as unknown as Response;
    if (u.includes("/documents")) return { ok: true, json: async () => [] } as unknown as Response;
    if (u.includes("/book-analysis")) return { ok: true, json: async () => [] } as unknown as Response;
    return { ok: true, json: async () => [] } as unknown as Response;
  });
}

describe("Inspector", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows all project state sections with loaded data", async () => {
    mockInspectorApi();
    render(<Inspector projectId="demo-project" />);

    await waitFor(() => expect(screen.getByText("Entities")).toBeDefined());
    expect(screen.getByText("Marco")).toBeDefined();
    expect(screen.getByText("Maria")).toBeDefined();

    expect(screen.getByText("Canon Facts")).toBeDefined();
    expect(screen.getByText(/age: 34/)).toBeDefined();

    expect(screen.getByText("Style Profile")).toBeDefined();
    expect(screen.getByText(/POV: close third/)).toBeDefined();
    expect(screen.getByText(/Tense: past/)).toBeDefined();
  });

  it("shows locked vs proposed distinction on facts", async () => {
    mockInspectorApi();
    render(<Inspector projectId="p1" />);

    await waitFor(() => expect(screen.getByText("Canon Facts")).toBeDefined());
    expect(screen.getByText("Locked")).toBeDefined();
    expect(screen.getByText("proposed")).toBeDefined();
  });

  it("opens provenance modal when fact is clicked", async () => {
    mockInspectorApi();
    render(<Inspector projectId="p1" />);

    await waitFor(() => expect(screen.getByText(/age: 34/)).toBeDefined());
    fireEvent.click(screen.getByText(/age: 34/));

    await waitFor(() => expect(screen.getByTestId("provenance-modal")).toBeDefined());
  });

  it("renders empty state messages when project has no data", async () => {
    mockInspectorApi([], [], null);
    render(<Inspector projectId="empty-project" />);

    await waitFor(() => expect(screen.getByText(/No entities yet/)).toBeDefined());
    expect(screen.getByText(/No facts yet/)).toBeDefined();
    expect(screen.getByText(/No style profile configured/)).toBeDefined();
  });
});
