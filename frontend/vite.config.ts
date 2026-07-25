import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      // Registration is deliberately handled with the small native API in main.tsx.
      injectRegister: false,
      includeAssets: ["favicon.svg"],
      manifest: {
        name: "Offline Flashcards",
        short_name: "Flashcards",
        description: "Your self-hosted, offline-first flashcards.",
        lang: "tr",
        theme_color: "#1d4ed8",
        background_color: "#eff6ff",
        display: "standalone",
        start_url: "/",
        icons: [
          { src: "pwa-192.svg", sizes: "192x192", type: "image/svg+xml", purpose: "any" },
          { src: "pwa-512.svg", sizes: "512x512", type: "image/svg+xml", purpose: "any" }
        ]
      },
      workbox: {
        navigateFallback: "/index.html",
        globPatterns: ["**/*.{js,css,html,svg,png,ico}"],
        runtimeCaching: [
          {
            urlPattern: ({ url }) => url.pathname.startsWith("/api/"),
            handler: "NetworkOnly"
          }
        ]
      }
    })
  ],
  server: {
    proxy: {
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000"
    }
  }
});
