import { test, expect } from "@playwright/test";

test.describe("LFLLME Smoke", () => {
  test("loads the writing workspace and project tools", async ({ page, request }) => {
    const response = await request.post("http://localhost:8000/projects", { data: { name: "Workspace smoke" } });
    expect(response.ok()).toBeTruthy();
    const project = await response.json();
    await page.goto("/");
    await expect(page.getByText("LFLLME", { exact: true })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Workspace controls" })).toBeVisible();

    await page.getByTestId("project-select").selectOption(project.id);
    await expect(page.getByText("Outline", { exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Entities" })).toBeVisible();
    await expect(page.getByText("Canon Facts")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Style Profile" })).toBeVisible();

    await expect(page.getByRole("button", { name: "Write next scene" })).toBeVisible();
  });

  test("health endpoint reachable (backend)", async ({ request }) => {
    // Direct backend health check — proves FastAPI is up alongside Vite
    const res = await request.get("http://localhost:8000/health");
    expect(res.ok()).toBeTruthy();
    const body = await res.json();
    expect(body.status).toBe("ok");
    expect(body.service).toBe("LFLLME");
  });
});
