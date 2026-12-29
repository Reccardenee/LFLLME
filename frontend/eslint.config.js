import tseslint from "typescript-eslint";

export default [
  { ignores: ["dist*/**", "playwright-report/**", "test-results/**"] },
  {
    files: ["**/*.ts", "**/*.tsx"],
    languageOptions: { parser: tseslint.parser },
    rules: {
      "no-debugger": "error",
      "no-dupe-keys": "error",
      "no-unreachable": "error",
    },
  },
];
