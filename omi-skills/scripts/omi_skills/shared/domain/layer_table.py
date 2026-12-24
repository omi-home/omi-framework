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
    while folder.startswith("./"):
        folder = folder[2:]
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
        if not isinstance(key, str):
            raise ConfigError(f"{where}: layer key {key!r} must be a string")
        folder = _folder(key)
        if folder != "internal" and not folder.startswith("internal/"):
            raise ConfigError(f"{where}: layer '{folder}' is not below 'internal/'")
        if folder == "internal":
            raise ConfigError(f"{where}: layer '{folder}' is not below 'internal/'")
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
