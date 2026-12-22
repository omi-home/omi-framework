// omi-skills: the library and direction rules of the Clean layout, with eslint's own rules only.
// omi-check enforces folders and flat files; this file checks parsed imports and calls.
// Keep the lists in step with omi_skills/architecture/domain/library_rules.py (a test compares them).
const NODE_IO = ["child_process", "fs", "http", "https", "net", "os"];
const HTTP_CLIENTS = ["axios", "ky", "got"];
const UI_LIBRARIES = ["react", "react-dom", "next"];

// A library, its subpaths and, for Node modules, the node: form: an anchored regex, so that
// ./net or ../model/next (our own modules) are not taken for the libraries.
const lib = (names, node = false) => `^${node ? "(node:)?" : ""}(${names.join("|")})(/.*)?$`;
// A layer folder, as a relative path (../api/x) or through an alias (@/features/orders/api/x).
const layer = (name) => [`**/${name}`, `**/${name}/**`];

const imports = (...patterns) => ({
  "no-restricted-imports": ["error", {
    patterns: patterns.map(([where, message]) => (typeof where === "string" ? { regex: where, message } : { group: where, message })),
  }],
});
const noFetch = {
  "no-restricted-globals": ["error", { name: "fetch", message: "Call fetch only in api/: move this call into the feature's api/ and reach it through use-cases/." }],
};
const toApi = (what) => `${what} must not import api/: call a function of use-cases/ instead (it calls api/).`;
const noIo = [lib(NODE_IO, true), "Node I/O belongs in api/: move this code into the feature's api/."];
const noHttp = [lib(HTTP_CLIENTS), "HTTP clients belong in api/: move this call into the feature's api/."];
const FILES = "{ts,tsx,js,jsx}";

const ENTRY_FILES = ["app/**", "src/app/**", "{,src/}{middleware,proxy,instrumentation}.{ts,js}"];

const omi = [
  {
    // model
    files: [`**/model/**/*.${FILES}`],
    rules: {
      ...imports(
        [layer("use-cases"), "model is pure: it must not import use-cases/. Move the code that needs it into use-cases/."],
        [layer("api"), "model is pure: it must not import api/. Move the code that needs it into use-cases/."],
        [layer("components"), "model is pure: it must not import components/."],
        [lib(UI_LIBRARIES), "model is pure: it must not import react, react-dom or next. Move the code into use-cases/ or components/."],
        noIo,
        noHttp,
      ),
      ...noFetch,
    },
  },
  {
    // use-cases
    files: [`**/use-cases/**/*.${FILES}`],
    rules: {
      ...imports([layer("components"), "use-cases/ must not import components/: components call use-cases, not the other way round."], noIo, noHttp),
      ...noFetch,
    },
  },
  {
    // api
    files: [`**/api/**/*.${FILES}`],
    rules: imports([layer("components"), "api/ must not import components/."]),
  },
  {
    // components
    files: [`**/components/**/*.${FILES}`],
    ignores: ["**/components/ui/**"],
    rules: {
      ...imports([layer("api"), toApi("A component")], noIo, noHttp),
      ...noFetch,
    },
  },
  {
    // entry
    files: ENTRY_FILES,
    rules: {
      ...imports([layer("api"), toApi("A page, route handler or entry file")]),
      ...noFetch,
    },
  },
];

export default omi;
