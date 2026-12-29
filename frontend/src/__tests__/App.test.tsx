import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import App from "../App";
import { getProjects } from "../api";

vi.mock("../api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api")>(),
  getProjects: vi.fn(),
  healthCheck: vi.fn().mockResolvedValue({ actual_provider: "mock" }),
}));

beforeEach(() => {
  vi.mocked(getProjects).mockResolvedValue([]);
});

describe("App", () => {
  it("renders LFLLME header", async () => {
    render(<App />);
    expect(screen.getByText("LFLLME")).toBeDefined();
    await screen.findByText("No project yet");
  });

  it("shows empty project prompt when no projects", async () => {
    render(<App />);
    expect(await screen.findByText(/No project yet/)).toBeDefined();
    expect(screen.getByText(/\+ Create First Project/)).toBeDefined();
  });

  it("shows a reconnect action when the project list is unavailable", async () => {
    vi.mocked(getProjects).mockRejectedValue(new Error("offline"));
    render(<App />);
    expect(await screen.findByRole("alert")).toBeDefined();
    expect(screen.getByRole("button", { name: "Retry connection" })).toBeDefined();
  });
});
