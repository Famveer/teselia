// make ui: construye en teselia/ui/ (lo sirve teselia serve y va en el paquete de PyPI).
// make ui-dev: http://localhost:5173 con recarga en vivo; /api va a teselia serve (127.0.0.1:8700)
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: { outDir: "../teselia/ui", emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:8700" } },
});
