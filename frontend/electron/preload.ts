import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("lfllme", {
  healthCheck: () => ipcRenderer.invoke("health-check"),
  generateScene: (payload: unknown) => ipcRenderer.invoke("generate-scene", payload),
});

declare global {
  interface Window {
    lfllme: {
      healthCheck: () => Promise<unknown>;
      generateScene: (payload: unknown) => Promise<unknown>;
    };
  }
}
