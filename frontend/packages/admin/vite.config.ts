import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

const proxyTarget =
  process.env.VITE_PROXY_TARGET ||
  process.env.VITE_API_BASE ||
  "http://127.0.0.1:5200";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@looma/shared-core": path.resolve(__dirname, "../shared-core/src"),
      "@admin": path.resolve(__dirname, "src"),
    },
  },
  server: {
    port: 5175,
    host: "0.0.0.0",
    allowedHosts: true,
    proxy: {
      "/v1": {
        target: proxyTarget,
        changeOrigin: true,
        secure: true,
      },
      "/health": {
        target: proxyTarget,
        changeOrigin: true,
        secure: true,
      },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
