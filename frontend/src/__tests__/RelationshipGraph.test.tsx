import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import RelationshipGraph from "../components/RelationshipGraph";

const ENTITIES = [
  { id: "e1", name: "Marco", type: "character" },
  { id: "e2", name: "Maria", type: "character" },
];
const GRAPH = {
  project_id: "p1",
  center: null,
  nodes: ENTITIES,
  edges: [{ id: "r1", source: "e1", target: "e2", relation: "trusts" }],
};

function mockApi(entities: unknown, graph: unknown) {
  global.fetch = vi.fn(async (url: unknown) => {
    const u = String(url);
    if (u.includes("/entities")) return { ok: true, json: async () => entities } as unknown as Response;
    if (u.includes("/relationships/graph")) return { ok: true, json: async () => graph } as unknown as Response;
    return { ok: false, status: 404, json: async () => ({}) } as unknown as Response;
  });
}

describe("RelationshipGraph", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders the graph section with temporal controls", () => {
    mockApi([], { nodes: [], edges: [] });
    render(<RelationshipGraph projectId="p1" />);
    expect(screen.getByText("Relationship Graph")).toBeDefined();
    expect(screen.getByText("All")).toBeDefined();
    expect(screen.getByText("chapter 5")).toBeDefined();
    expect(screen.getByText("chapter 18")).toBeDefined();
  });

  it("shows empty state on a project with no entities (no 422)", async () => {
    mockApi([], { nodes: [], edges: [] });
    render(<RelationshipGraph projectId="p1" />);
    await waitFor(() =>
      expect(screen.getByText("No relationships are recorded for this project at this point in time.")).toBeDefined()
    );
  });

  it("renders project-wide graph nodes and entity count", async () => {
    mockApi(ENTITIES, GRAPH);
    render(<RelationshipGraph projectId="p1" />);
    await waitFor(() => expect(screen.getByText("2 entities")).toBeDefined());
    expect(screen.getByText("Marco")).toBeDefined();
    expect(screen.getByText("Maria")).toBeDefined();
  });

  it("switches temporal filter on button click", async () => {
    mockApi(ENTITIES, GRAPH);
    render(<RelationshipGraph projectId="p1" />);
    await waitFor(() => expect(screen.getByText("2 entities")).toBeDefined());
    fireEvent.click(screen.getByText("chapter 18"));
    await waitFor(() => expect(screen.getByText("2 entities")).toBeDefined());
  });

  it("shows selected node details on click", async () => {
    mockApi(ENTITIES, GRAPH);
    render(<RelationshipGraph projectId="p1" />);
    await waitFor(() => expect(screen.getByText("Marco")).toBeDefined());
    fireEvent.click(screen.getByText("Marco"));
    expect(screen.getByText(/Selected:/)).toBeDefined();
  });
});
