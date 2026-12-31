"""A Go app's declared layers and their allowed imports (pure)."""
from dataclasses import dataclass


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class LayerTable:
    imports: dict[str, tuple[str, ...]]
    pure: tuple[str, ...] = ()


def _folder(value: str) -> str:
    folder = value.replace("\\", "/")
    if folder.startswith("/"):
        return folder
    return "/".join(p for p in folder.split("/") if p and p != ".")


def parse(raw: dict, where: str) -> LayerTable | None:
    """The `layers`/`pure_layers` of one app, or None when it declares none.

    `where` starts every error message (e.g. `<source>: skills.apps[0]`)."""
    if "layers" not in raw:
        if "pure_layers" in raw:
            raise ConfigError(f"{where}: 'pure_layers' without 'layers'")
        return None
    stack = raw.get("stack")
    if stack != "go":
        raise ConfigError(f"{where}: 'layers' needs stack 'go', got '{stack}'")
    layers = raw["layers"]
    if not isinstance(layers, dict) or not layers:
        raise ConfigError(f"{where}: 'layers' must be a non-empty object")
    imports: dict[str, tuple[str, ...]] = {}
    for key, value in layers.items():
        folder = _folder(key)
        if folder.split("/")[0] == "cmd":
            raise ConfigError(f"{where}: layer '{folder}' is the entry, not a layer")
        if not folder or folder.startswith("/"):
            raise ConfigError(f"{where}: layer '{key}' must be a folder below the app")
        if ".." in folder.split("/"):
            raise ConfigError(f"{where}: layer '{folder}' must not contain '..'")
        if folder in imports:
            raise ConfigError(f"{where}: layer '{key}' duplicates '{folder}'")
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{where}: imports of '{folder}' must be a list of strings")
        imports[folder] = tuple(_folder(v) for v in value)
    for folder, allowed in imports.items():
        for target in allowed:
            if target not in imports:
                raise ConfigError(f"{where}: '{folder}' may import '{target}', which is no layer")
    pure_raw = raw.get("pure_layers", [])
    if not isinstance(pure_raw, list) or not all(isinstance(v, str) for v in pure_raw):
        raise ConfigError(f"{where}: 'pure_layers' must be a list of strings")
    pure = tuple(_folder(v) for v in pure_raw)
    for layer in pure:
        if layer not in imports:
            raise ConfigError(f"{where}: pure layer '{layer}' is no layer")
    return LayerTable(imports, pure)


def describe(path: str, table: LayerTable) -> list[str]:
    """The conventions lines naming one app's declared layers, in table order."""

    def one(layer: str, allowed: tuple[str, ...]) -> str:
        others = [a for a in allowed if a != layer]
        text = ("imports no other layer" if not others
                else "may import " + ", ".join(f"`{a}`" for a in others))
        if layer in table.pure:
            text += "; no I/O packages"
        return f"  - `{layer}`: {text}"

    lines = [f"- `{path}`: laid out by layer; this replaces the feature layout there. "
             "`cmd/` may import every layer."]
    lines += [one(layer, allowed) for layer, allowed in table.imports.items()]
    return lines
