import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ProvenanceModal from "../components/ProvenanceModal";

describe("ProvenanceModal", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders nothing when factId is null", () => {
    const { container } = render(<ProvenanceModal factId={null} onClose={vi.fn()} />);
    expect(container.innerHTML).toBe("");
  });

  it("fetches and shows provenance", async () => {
    const fact = {
      id: "f1",
      key: "age",
      value: 34,
      provenance: { chapter: 18, human_confirmed: true },
      source: "user",
      confidence: 1.0,
      is_locked: true,
    };
    global.fetch = vi.fn(async () => ({ ok: true, json: async () => fact } as unknown as Response));
    render(<ProvenanceModal factId="f1" onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/Provenance/)).toBeDefined());
    expect(screen.getByText(/Fact:/)).toBeDefined();
    expect(screen.getByText(/user/)).toBeDefined();
    expect(screen.getByText(/18/)).toBeDefined();
  });

  it("shows fallback when fetch fails", async () => {
    global.fetch = vi.fn(async () => ({ ok: false, status: 404 } as unknown as Response));
    render(<ProvenanceModal factId="nope" onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/Fact not found/)).toBeDefined());
  });

  it("calls onClose when overlay clicked", async () => {
    const onClose = vi.fn();
    global.fetch = vi.fn(async () => ({ ok: true, json: async () => ({ id: "f1", key: "k", value: "v", provenance: {}, source: "user", confidence: 1, is_locked: false }) } as unknown as Response));
    render(<ProvenanceModal factId="f1" onClose={onClose} />);
    await waitFor(() => expect(screen.getByTestId("provenance-modal")).toBeDefined());
    fireEvent.click(screen.getByTestId("provenance-modal"));
    expect(onClose).toHaveBeenCalled();
  });

  it("close button works", async () => {
    const onClose = vi.fn();
    global.fetch = vi.fn(async () => ({ ok: true, json: async () => ({ id: "f1", key: "k", value: "v", provenance: {}, source: "user", confidence: 1, is_locked: false }) } as unknown as Response));
    render(<ProvenanceModal factId="f1" onClose={onClose} />);
    await waitFor(() => expect(screen.getByTestId("provenance-close")).toBeDefined());
    fireEvent.click(screen.getByTestId("provenance-close"));
    expect(onClose).toHaveBeenCalled();
  });
});
