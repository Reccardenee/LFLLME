import { app, BrowserWindow, ipcMain } from "electron";
import { join } from "path";
import { randomUUID } from "crypto";

let win: BrowserWindow | null = null;

function createWindow() {
  win = new BrowserWindow({
    width: 1400,
    height: 900,
    show: false,
    backgroundColor: "#fafaf9",
    webPreferences: {
      preload: join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const isDev = !app.isPackaged;
  if (isDev) {
    win.loadURL("http://localhost:5173");
    win.webContents.openDevTools();
  } else {
    win.loadFile(join(__dirname, "../dist/index.html"));
  }

  win.once("ready-to-show", () => win?.show());
}

app.whenReady().then(createWindow);

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});

// IPC: bridge to FastAPI backend (example)
ipcMain.handle("health-check", async () => {
  try {
    const res = await fetch("http://localhost:8000/health");
    return await res.json();
  } catch (e) {
    return { status: "offline", error: String(e) };
  }
});

ipcMain.handle("generate-scene", async (_e, payload: { project_id: string; task: string; context: unknown }) => {
  const key = randomUUID();
  const queued = await fetch("http://localhost:8000/generate?sync=false", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": key },
    body: JSON.stringify({ project_id: payload.project_id, task: payload.task, context: payload.context }),
  });
  if (!queued.ok) {
    throw new Error(`generateScene ${queued.status}: ${await queued.text()}`);
  }
  const { run_id } = await queued.json() as { run_id: string };
  const deadline = Date.now() + 10 * 60 * 1000;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 2000));
    const status = await fetch(`http://localhost:8000/generation_runs/${encodeURIComponent(run_id)}`);
    if (!status.ok) throw new Error(`generation run ${status.status}: ${await status.text()}`);
    const run = await status.json();
    if (["validated", "failed", "committed", "rejected"].includes(run.status)) {
      if (run.status === "failed") throw new Error(run.warnings?.[0] || "Generation failed");
      return run;
    }
  }
  throw new Error("Generation timed out after 10 minutes");
});
