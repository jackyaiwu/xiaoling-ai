import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import svgr from "vite-plugin-svgr";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const proxyTarget = env.VITE_DEV_PROXY_TARGET || "http://127.0.0.1:8010";

  return {
    plugins: [
      react(),
      svgr({
        svgrOptions: {
          icon: true,
          exportType: "named",
          namedExport: "ReactComponent",
        },
      }),
    ],
    server: {
      port: 8019,
      proxy: {
        "/adm": {
          target: proxyTarget,
          changeOrigin: true,
        },
        "/pbl": {
          target: proxyTarget,
          changeOrigin: true,
        },
        "/usr": {
          target: proxyTarget,
          changeOrigin: true,
        },
        "/dev": {
          target: proxyTarget,
          changeOrigin: true,
          ws: true,
        },
      },
    },
  };
});
