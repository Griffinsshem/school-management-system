import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Pages behind the login call the API with `appApi`, which sends the
  // person to log in when the session has ended (see src/lib/api.ts). Only
  // the pages before the login use the plain `api`.
  {
    files: ["src/app/**/*.{ts,tsx}"],
    ignores: [
      "src/app/login/**",
      "src/app/invitations/accept/**",
      "src/app/forgot-password/**",
      "src/app/reset-password/**",
    ],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          paths: [
            {
              name: "@/lib/api",
              importNames: ["api"],
              message: "Use appApi on pages behind the login: it handles an ended session.",
            },
          ],
        },
      ],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
