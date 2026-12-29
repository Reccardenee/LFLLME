import { describe, it, expect, vi, beforeEach } from "vitest";
import { generateScene } from "../api";

describe("api", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    // Clear Electron bridge if present
    // @ts-ignore
    delete (window as any).lfllme;
  });

  it("calls fetch when no Electron bridge", async () => {
    const mockJson = { draft: "MOCK", accepted: true };
    global.fetch = vi.fn(async () =>
      ({ json: async () => mockJson, ok: true } as unknown as Response)
    );

    const res = await generateScene("pid", "Write", { canon: "Marco is 34" });
    expect(fetch).toHaveBeenCalledWith(
      "http://localhost:8000/generate",
      expect.objectContaining({ method: "POST" })
    );
    expect(res).toEqual(mockJson);
  });

  it("prefers Electron IPC when available", async () => {
    const mockRes = { draft: "ELECTRON_MOCK", accepted: true };
    // @ts-ignore
    (window as any).lfllme = { generateScene: vi.fn(async () => mockRes) };

    // fetch should NOT be called
    global.fetch = vi.fn(async () => {
      throw new Error("should not be called");
    });

    const res = await generateScene("pid", "Task", {});
    expect((window as any).lfllme.generateScene).toHaveBeenCalledWith({
      project_id: "pid",
      task: "Task",
      context: {},
    });
    expect(res).toEqual(mockRes);
  });
});
