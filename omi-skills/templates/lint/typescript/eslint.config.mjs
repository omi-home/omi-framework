import js from "@eslint/js";
import tseslint from "typescript-eslint";
import omi from "./eslint.omi.mjs";

const config = [
  { ignores: ["dist/**", "build/**", "coverage/**", ".wrangler/**"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...omi,
];

export default config;
