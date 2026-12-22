"""Linter facts per stack: the command for `verify`, the config names the linter accepts, how to install it."""

LINT_COMMANDS = {
    "go": "golangci-lint run ./...",
    "react": "npx --no-install eslint .",
    "nextjs": "npx --no-install eslint .",
}

_ESLINT = tuple(f"eslint.config.{ext}" for ext in ("js", "mjs", "cjs", "ts", "mts", "cts"))
CONFIG_NAMES = {
    "go": tuple(f".golangci.{ext}" for ext in ("yml", "yaml", "toml", "json")),
    "react": _ESLINT,
    "nextjs": _ESLINT,
}

INSTALL_HINTS = {
    "go": "go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@latest",
    "react": "npm install --save-dev eslint @eslint/js typescript-eslint eslint-plugin-react-hooks",
    "nextjs": "npm install --save-dev eslint @eslint/js typescript-eslint eslint-config-next",
}

# eslint 8 style configs: eslint 9+ ignores them once an eslint.config.* exists.
LEGACY_ESLINT = tuple(f".eslintrc{ext}" for ext in ("", ".js", ".cjs", ".yaml", ".yml", ".json"))

OMI_ESLINT = "eslint.omi.mjs"
IMPORT_LINE = f'import omi from "./{OMI_ESLINT}";'
