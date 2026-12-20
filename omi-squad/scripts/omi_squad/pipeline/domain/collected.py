"""Whether a verify command collects a test file (pure).

A token covers a file when it is a folder above it, a glob that matches it (`**` any depth, otherwise `*`
stays within one segment), or `./...`. A command with no path token for that file's kind covers every file
of the kind. Tokens are relative to the command's app folder, which may itself sit inside the repo. shortcut:
a script path (`scripts/run_tests.sh`) is not a path token, so the command counts as tokenless for its kind.
"""
import fnmatch
import re
import shlex

_RUNNERS = (
    ("go", re.compile(r"\bgo\s+test\b")),
    ("dotnet", re.compile(r"\bdotnet\s+test\b")),
    ("pytest", re.compile(r"\bpytest\b|python[0-9.]*\s+-m\s+(pytest|unittest)\b|\bunittest\b")),
    ("node", re.compile(r"\bnode\s+--test\b|\bnpm\s+(?:test|run\s+\w*test)|\byarn\s+test\b|\bpnpm\s+(?:test|run\s+\w*test)")),
)
_SUFFIX_KINDS = (((".go",), "go"), ((".cs",), "dotnet"),
                 ((".py",), "pytest"), ((".mjs", ".js", ".cjs", ".ts", ".tsx"), "node"))
_SKIP_VALUE = ("-c", "-k", "-m", "--deselect", "--ignore", "--ignore-glob", "--rootdir")


def _kind_of(path):
    for suffixes, kind in _SUFFIX_KINDS:
        if path.endswith(suffixes):
            return kind
    return None


def _norm(path):
    path = path.strip().strip("'\"")
    while path.startswith("./") and path != "./...":
        path = path[2:]
    return path.rstrip("/")


def _glob_matches(token, path):
    return _match_segments(token.split("/"), path.split("/"))


def _match_segments(pattern, parts):
    if not pattern:
        return not parts
    head, rest = pattern[0], pattern[1:]
    if head == "**":
        return any(_match_segments(rest, parts[i:]) for i in range(len(parts) + 1))
    if not parts:
        return False
    return fnmatch.fnmatchcase(parts[0], head) and _match_segments(rest, parts[1:])


def _join(*parts):
    return "/".join(p for p in parts if p and p != ".")


def _is_path_token(token, kind=None):
    tok = _norm(token) if token else ""
    if not tok or tok in (".", ".."):
        return False
    if tok.endswith((".sh", ".bash", ".zsh")):
        return False
    if tok == "./...":
        return kind == "go"
    if any(c in tok for c in "*?["):
        return _kind_of(_test_example(tok)) in (None, kind) or kind is None
    if "/" in tok:
        # A folder or file: counts only when its (example) kind matches, or it has no test suffix.
        return _kind_of(tok) is None or _kind_of(tok) == kind
    return False


def _words(command):
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    tokens, skip = [], False
    for word in words:
        if skip:
            skip = False
            continue
        if word in _SKIP_VALUE:
            skip = True
            continue
        if word.startswith("-"):
            continue
        tokens.append(word)
    return tokens


def _ellipsis(token):
    """(prefix,) when `token` ends in `/...`, else None. `./...` has an empty prefix."""
    if token == "./..." or token == "...":
        return ""
    if token.endswith("/..."):
        return _norm(token[:-4])
    return None


def _folder_or_glob_covers(token, path):
    token = _norm(token)
    if token == ".":
        return True
    return path == token or path.startswith(token + "/") or _glob_matches(token, path)


def _token_covers(token, repo_relative, app, app_relative):
    prefix = _ellipsis(token.strip("'\""))
    if prefix is not None:
        if app_relative is not None and (not prefix or app_relative == prefix or app_relative.startswith(prefix + "/")):
            return True
        base = _join(app, prefix)
        return bool(base) and (repo_relative == base or repo_relative.startswith(base + "/"))
    if _folder_or_glob_covers(token, repo_relative):
        return True
    if app_relative is not None and _folder_or_glob_covers(token, app_relative):
        return True
    if bool(app):
        return _folder_or_glob_covers(_join(app, _norm(token)), repo_relative)
    return _folder_or_glob_covers(_norm(token), repo_relative)


def _test_example(token):
    # A concrete example path a glob could match, for judging the token's kind.
    out = []
    for seg in token.split("/"):
        if seg == "**":
            out.append("x")
        else:
            out.append(seg.replace("**", "x").replace("*", "x").replace("?", "x").replace("[", "").replace("]", ""))
    return "/".join(out)


def _part_covers(path, app_dir, part):
    kind = _kind_of(path)
    runner = _runner_of(part)
    if runner is not None and kind is not None and runner != kind:
        return False
    app = _norm(app_dir) if app_dir else ""
    app_relative = path[len(app) + 1:] if app and path.startswith(app + "/") else None
    path_tokens = [t for t in _words(part) if _is_path_token(t.strip("'\""), kind)]
    if not path_tokens:
        return True
    return any(_token_covers(token, path, app, app_relative) for token in path_tokens)


def _runner_of(part):
    return next((name for name, pattern in _RUNNERS if pattern.search(part)), None)


def _is_script_word(word):
    return _norm(word).endswith((".sh", ".bash", ".zsh"))


def _judged_part(part):
    """A chain part that can collect tests: one with a runner, or a `.sh` script invocation.
    `cd app`, `echo done`, `[ -d x ]` never judge alone (they would cover every file)."""
    if _runner_of(part) is not None:
        return True
    return any(_is_script_word(word.strip("'\"")) for word in _words(part))


def _covers(path, app_dir, command):
    parts = re.split(r"\s*(?:&&|\|\||;)\s*", command)
    judged = [part for part in parts if _judged_part(part)]
    if not judged:
        judged = [command]
    return any(_part_covers(path, app_dir, part) for part in judged)


def uncollected(test_paths: list[str], commands: list[tuple[str, str]]) -> list[str]:
    """The new test files no verify command covers, in input order."""
    return [path for path in test_paths if not any(_covers(path, app_dir, command) for app_dir, command in commands)]
