// Lint for real problems only (hooks rules, unused code, obvious bugs); no
// style rules -- formatting is left as it is.
import js from "@eslint/js";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";

export default tseslint.config(
  // components/ui is vendored shadcn code, kept as generated.
  { ignores: ["dist", "node_modules", "../app/static", "src/components/ui/**"] },
  {
    files: ["src/**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    plugins: { "react-hooks": reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // The API layer returns loosely typed JSON in places; tightening it is
      // its own job, not a lint failure.
      "@typescript-eslint/no-explicit-any": "off",
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
      // `try { localStorage... } catch {}` is deliberate: storage can be
      // blocked, and the page works without it.
      "no-empty": ["error", { allowEmptyCatch: true }],
    },
  },
);
