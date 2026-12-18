import path from "path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const API_TARGET = "http://127.0.0.1:8000";

const proxyPaths = [
  "/api",
  "/operations",
  "/reports",
  "/imports",
  "/jobs",
  "/alerts",
  "/metrics",
  "/chat",
  "/watches",
  "/selection",
  "/static",
];

const proxyConfig = Object.fromEntries(
  proxyPaths.map((prefix) => [
    prefix,
    {
      target: API_TARGET,
      changeOrigin: true,
      headers: { origin: API_TARGET },
    },
  ]),
);

export default defineConfig(({ command }) => ({
  base: command === "build" ? "/static/dist/" : "/",
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    port: 5173,
    proxy: proxyConfig,
  },
  build: {
    outDir: "../app/static/dist",
    emptyOutDir: true,
    sourcemap: false,
  },
}));
