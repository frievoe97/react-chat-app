import {defineConfig} from "vitest/config";
export default defineConfig({
  test: {
    coverage: {
      provider: "v8",
      include: ["src/api.ts","src/crypto.ts","src/realtime.ts","src/navigation.ts"],
      reporter: ["text","html","json-summary"],
      thresholds: {lines:90, statements:90, functions:90, branches:80},
    },
  },
});
