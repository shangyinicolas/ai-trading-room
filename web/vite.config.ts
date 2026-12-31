import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";
import { defineConfig } from "vitest/config";

const backend = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: "autoUpdate",
      // No offline mode in the first version: offline shows "not connected".
      workbox: { navigateFallbackDenylist: [/^\/api/, /^\/ws/] },
      manifest: {
        name: "AI Trader Meeting Room",
        short_name: "Meeting Room",
        start_url: "/",
        display: "standalone",
        background_color: "#0f172a",
        theme_color: "#0f172a",
        icons: [{ src: "/icon.svg", sizes: "any", type: "image/svg+xml" }],
      },
    }),
  ],
  server: {
    proxy: {
      // Keep the browser's Host: the backend accepts a write only when its
      // Origin matches the Host it was reached under.
      "/api": { target: backend, changeOrigin: false },
      "/ws": { target: backend, ws: true, changeOrigin: false },
    },
  },
  test: {
    environment: "jsdom",
    globals: false,
    // The page shows the viewer's own time zone; tests need a fixed one.
    env: { TZ: "Australia/Sydney" },
    // Shared CI runners are several times slower than a laptop; the defaults
    // (5 s per test, 1 s per findBy) made unrelated tests fail at random.
    testTimeout: 20_000,
    setupFiles: ["./src/testSetup.ts"],
  },
});
