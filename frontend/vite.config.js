import path from "path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// El build (`npm run build`) queda en frontend/dist/, que FastAPI monta en
// "/" (ver app/main.py). En dev (`npm run dev`) el proxy manda /api, /events,
// /config, etc. al backend FastAPI en :8000 para no pelear con CORS.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
