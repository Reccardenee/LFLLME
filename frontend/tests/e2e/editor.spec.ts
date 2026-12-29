import { expect, test } from "@playwright/test";

const api = "http://localhost:8000";

test.beforeEach(async ({ page, request }, info) => {
  const projectResponse = await request.post(`${api}/projects`, { data: { name: info.title } });
  expect(projectResponse.ok()).toBeTruthy();
  const project = await projectResponse.json();
  for (const [position, title] of ["The Letter", "The Reply"].entries()) {
    const response = await request.post(`${api}/documents`, {
      data: {
        project_id: project.id, type: "chapter", position, title,
        content: "<p>Marco entered the kitchen.</p><p>The letter was on the table.</p><p>It was sealed.</p>",
      },
    });
    expect(response.ok()).toBeTruthy();
  }
  await page.goto("/");
  await page.getByTestId("project-select").selectOption(project.id);
  await page.getByRole("button", { name: "The Letter", exact: true }).click();
  await expect(page.locator(".tiptap")).toContainText("Marco entered the kitchen.");
});

test("can type and save prose", async ({ page }) => {
  const editor = page.locator(".tiptap");
  await editor.press("Control+End");
  await page.keyboard.insertText(" Maria had left a note.");
  await expect(editor).toContainText("Maria had left a note.");
  await expect(page.getByRole("status", { name: "" }).filter({ hasText: /^Saved$/ })).toBeVisible();
});

test("toolbar applies heading and bold formatting", async ({ page }) => {
  await page.locator(".tiptap").press("Control+a");
  await page.getByRole("button", { name: "H1", exact: true }).click();
  await expect(page.locator(".tiptap h1")).toHaveCount(3);
  await page.locator(".tiptap").press("Control+a");
  await page.getByRole("button", { name: "B", exact: true }).click();
  await expect(page.locator(".tiptap h1 strong")).toHaveCount(3);
});

test("word count updates", async ({ page }) => {
  await expect(page.getByText(/^Words: 13/)).toBeVisible();
  await page.locator(".tiptap").press("Control+End");
  await page.keyboard.insertText(" Blue wax.");
  await expect(page.getByText(/^Words: 15/)).toBeVisible();
});

test("changing documents flushes the latest edit", async ({ page }) => {
  const editor = page.locator(".tiptap");
  await editor.press("Control+End");
  await page.keyboard.insertText(" Preserve this sentence.");
  await page.getByRole("button", { name: "The Reply", exact: true }).click();
  await expect(page.getByRole("heading", { name: "The Reply" })).toBeVisible();
  await expect(editor).not.toContainText("Preserve this sentence.");
  await page.getByRole("button", { name: "The Letter", exact: true }).click();
  await expect(editor).toContainText("Preserve this sentence.");
});

test("the narrow workspace keeps the page usable and exposes both drawers", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const editor = page.locator(".tiptap");
  await expect(editor).toBeVisible();
  const geometry = await page.evaluate(() => ({
    viewport: innerWidth,
    page: document.documentElement.scrollWidth,
    manuscript: document.querySelector("main")?.clientWidth ?? 0,
  }));
  expect(geometry.page).toBe(geometry.viewport);
  expect(geometry.manuscript).toBeGreaterThan(300);
  await page.getByRole("button", { name: "Outline", exact: true }).click();
  await expect(page.getByRole("button", { name: "The Reply", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "The Reply", exact: true })).toBeHidden();
  await page.getByRole("button", { name: "Inspector", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Entities" })).toBeVisible();
});

test("generation stays a proposal until review and preserves the selected scene", async ({ page }) => {
  const editor = page.locator(".tiptap");
  await page.getByLabel("Scene directive").fill("Write about the lantern");
  await page.getByRole("button", { name: "Write next scene" }).click();
  const review = page.getByRole("dialog", { name: "Draft review" });
  await expect(review.getByText("Validated", { exact: true })).toBeVisible();
  await expect(editor).toContainText("Marco entered the kitchen");
  await expect(review.getByLabel("Scene text changes").locator("ins").first()).toBeVisible();
  await review.getByRole("button", { name: "Replace scene", exact: true }).click();
  await expect(review).toBeHidden();
  await expect(editor).toContainText("[MOCK:mock-large]");
  await expect(page.getByRole("heading", { name: "The Letter", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Generation history" }).click();
  const history = page.getByRole("dialog", { name: "Generation history" });
  await history.getByRole("button", { name: /Write about the lantern/ }).click();
  await expect(review.getByText("Applied", { exact: true })).toBeVisible();
  await expect(review.getByRole("button", { name: "Replace scene" })).toBeHidden();
});
