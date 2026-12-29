import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import BenchmarkPanel from "../components/BenchmarkPanel";

describe("BenchmarkPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders buttons and help text", () => {
    render(<BenchmarkPanel />);
    expect(screen.getByText("Benchmark")).toBeDefined();
    expect(screen.getByTestId("bench-small")).toBeDefined();
    expect(screen.getByTestId("bench-medium")).toBeDefined();
    expect(screen.getByText(/Run a synthetic benchmark/)).toBeDefined();
  });

  it("runs small benchmark and shows results", async () => {
    const mockResults = {
      results: {
        small: {
          continuity_accuracy: 0.95,
          character_consistency: 0.9,
          style_consistency: 0.85,
          retrieval_recall: 0.8,
          context_efficiency: 0.9,
          revision_rate: 0.1,
          acceptance_rate: 0.95,
          overall: 0.88,
        },
      },
    };
    global.fetch = vi.fn(async () =>
      ({ ok: true, json: async () => mockResults } as unknown as Response)
    );

    render(<BenchmarkPanel />);
    fireEvent.click(screen.getByTestId("bench-small"));

    await waitFor(() => expect(screen.getByText(/small — overall 0.88/)).toBeDefined());
    expect(screen.getByText(/Continuity: 95%/)).toBeDefined();
    expect(screen.getByText(/Accept: 95%/)).toBeDefined();
  });

  it("shows error on fetch failure", async () => {
    global.fetch = vi.fn(async () => {
      throw new Error("network down");
    });

    render(<BenchmarkPanel />);
    fireEvent.click(screen.getByTestId("bench-small"));

    await waitFor(() => expect(screen.getByText(/Error:/)).toBeDefined());
    expect(screen.getByText(/network down/)).toBeDefined();
  });

  it("handles HTTP error", async () => {
    global.fetch = vi.fn(async () => ({ ok: false, status: 500 } as unknown as Response));

    render(<BenchmarkPanel />);
    fireEvent.click(screen.getByTestId("bench-medium"));

    await waitFor(() => expect(screen.getByText(/Error:/)).toBeDefined());
  });
});
