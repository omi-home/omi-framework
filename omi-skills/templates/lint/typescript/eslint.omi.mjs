// omi-skills: the layer and library rules of the Clean layout for a TypeScript API, with eslint's own rules only.
// omi-check enforces folders and flat files; this file checks parsed imports and calls.
// Keep the lists in step with omi_lint/architecture/domain/library_rules.py (a test compares them).
const NODE_IO = ["child_process", "fs", "http", "https", "net", "os"];
const HTTP_CLIENTS = ["axios", "ky", "got"];
const FRAMEWORKS = ["express", "fastify", "hono", "koa"];
const DATABASE_DRIVERS = ["better-sqlite3", "drizzle-orm", "ioredis", "kysely", "mongodb", "mysql2", "pg", "postgres", "@prisma/client"];

// A library, its subpaths and, for Node modules, the node: form: an anchored regex, so that
// ./net or ../model/pg (our own modules) are not taken for the libraries.
const lib = (names, node = false) => `^${node ? "(node:)?" : ""}(${names.join("|")})(/.*)?$`;
// A layer folder, as a relative path (../adapters/x) or through an alias (@/features/orders/adapters/x).
const layer = (name) => [`**/${name}`, `**/${name}/**`];
const ENTRY = ["**/entry/**"];
const PORTS_FILES = ["**/features/*/ports.ts", "**/shared/ports.ts"];
const PORTS_IMPORTS = ["**/ports", "**/ports.ts", "**/ports.js"];

const imports = (...patterns) => ({
  "no-restricted-imports": ["error", {
    patterns: patterns.map(([where, message]) => (typeof where === "string" ? { regex: where, message } : { group: where, message })),
  }],
});
const noFetch = {
  "no-restricted-globals": ["error", { name: "fetch", message: "Call fetch only in adapters/ or entry/: move this call into adapters/ and reach it through ports.ts." }],
};
const noIo = [lib(NODE_IO, true), "Node I/O belongs in adapters/: move this code into adapters/ and reach it through ports.ts."];
const noHttp = [lib(HTTP_CLIENTS), "HTTP clients belong in adapters/: move this call into adapters/ and reach it through ports.ts."];
const noFramework = [lib(FRAMEWORKS), "Web frameworks belong in entry/: move the route into entry/ and pass the value in."];
const noDb = [lib(DATABASE_DRIVERS), "Database drivers belong in adapters/: move the SQL into adapters/ and reach it through ports.ts."];
const FILES = "{ts,tsx,js,jsx}";

const omi = [
  {
    // domain
    files: [`**/features/*/domain/**/*.${FILES}`, `**/shared/domain/**/*.${FILES}`],
    ignores: ["**/*.{test,spec}.*"],
    rules: {
      ...imports(
        [layer("use-cases"), "domain is pure: it must not import use-cases/. Move the code that needs it into use-cases/."],
        [layer("adapters"), "domain is pure: it must not import adapters/. Move the code that needs it into use-cases/."],
        [PORTS_IMPORTS, "domain is pure: it must not import ports.ts. Move the code that needs it into use-cases/."],
        [ENTRY, "domain is pure: it must not import entry/: entry/ wires the parts: pass the value in."],
        noIo, noHttp, noFramework, noDb,
      ),
      ...noFetch,
    },
  },
  {
    // ports
    files: PORTS_FILES,
    rules: {
      ...imports(
        [layer("use-cases"), "ports.ts must not import use-cases/: keep ports.ts to interfaces over domain types."],
        [layer("adapters"), "ports.ts must not import adapters/: keep ports.ts to interfaces over domain types."],
        [ENTRY, "ports.ts must not import entry/: entry/ wires the parts and passes the adapter in."],
        noIo, noHttp, noFramework, noDb,
      ),
      ...noFetch,
    },
  },
  {
    // use-cases
    files: [`**/features/*/use-cases/**/*.${FILES}`, `**/shared/use-cases/**/*.${FILES}`],
    ignores: ["**/*.{test,spec}.*"],
    rules: {
      ...imports(
        [layer("adapters"), "use-cases/ must not import adapters/: name what you need in ports.ts and let entry/ pass the adapter in."],
        [ENTRY, "use-cases/ must not import entry/: entry/ wires the parts: pass the value in."],
        noIo, noHttp, noFramework, noDb,
      ),
      ...noFetch,
    },
  },
  {
    // adapters
    files: [`**/features/*/adapters/**/*.${FILES}`, `**/shared/adapters/**/*.${FILES}`],
    ignores: ["**/*.{test,spec}.*"],
    rules: imports([ENTRY, "adapters/ must not import entry/: entry/ wires the parts: pass the value in."]),
  },
];

export default omi;
