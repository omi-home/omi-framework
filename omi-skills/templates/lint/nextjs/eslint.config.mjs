import js from "@eslint/js";
import tseslint from "typescript-eslint";
import nextVitals from "eslint-config-next/core-web-vitals";
import omi from "./eslint.omi.mjs";

const config = [
  { ignores: [".next/**", "out/**", "build/**", "coverage/**", "next-env.d.ts"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...nextVitals,
  ...omi,
];

export default config;
