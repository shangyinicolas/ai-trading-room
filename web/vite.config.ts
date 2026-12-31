import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { VitePWA } from "vite-plugin-pwa";
import { defineConfig } from "vitest/config";

const backend = "http://127.0.0.1:8000";

const demoTags = {
  title: "AI Trading Room: watch AI roles argue about a trade",
  description:
    "Analysts, a bull, a bear and a portfolio manager debate a stock, then code checks the order. A recorded demo; open source, self-hosted.",
  image:
    "https://raw.githubusercontent.com/shangyinicolas/ai-trading-room/main/docs/images/meeting-room.png",
};

/** The online demo's own title and link preview. */
const demoHead: Plugin = {
  name: "demo-head",
  transformIndexHtml: (html) => ({
    html: html.replace(
      /<title>.*<\/title>/,
      `<title>${demoTags.title}</title>`,
    ),
    tags: [
      { name: "description", content: demoTags.description },
      { property: "og:title", content: demoTags.title },
      { property: "og:description", content: demoTags.description },
      { property: "og:image", content: demoTags.image },
      { name: "twitter:card", content: "summary_large_image" },
    ].map((attrs) => ({ tag: "meta", attrs, injectTo: "head" as const })),
  }),
};

export default defineConfig(({ mode }) => ({
  // The online demo is a project page on GitHub Pages, under the repo's name.
  base: mode === "demo" ? "/ai-trading-room/" : "/",
  build: { outDir: mode === "demo" ? "dist-demo" : "dist" },
  plugins: [
    react(),
    tailwindcss(),
    mode === "demo"
      ? demoHead
      : VitePWA({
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
}));
