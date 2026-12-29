import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
const target = process.env.API_PROXY_TARGET || "http://localhost:8000";
export default defineConfig({plugins:[react()],build:{rollupOptions:{output:{manualChunks(id){if(id.includes("/node_modules/openpgp/"))return "openpgp";}}}},server:{proxy:{"/api":{target},"/ws":{target,ws:true}}}});
