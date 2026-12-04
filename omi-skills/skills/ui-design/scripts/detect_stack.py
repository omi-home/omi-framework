"""Detect the UI stack of a project, for `search.py --stack`.

python detect_stack.py [folder]

Pass the folder of the UI app: in a monorepo, the UI package (e.g. apps/web), not the repo root.

Prints the primary stack first, then extra stacks that also have guidance (shadcn,
html-tailwind, threejs), one per line; prints `unknown` when nothing is detectable.
"""
import json
import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {"node_modules", "bin", "obj", "build", "dist", "out", "vendor", "venv", "__pycache__", "Pods"}

# package.json dependency → stack, most specific first.
JS_STACKS = [
    ("react-native", "react-native"), ("next", "nextjs"), ("@nuxt/ui", "nuxt-ui"), ("nuxt", "nuxtjs"),
    ("astro", "astro"), ("@angular/core", "angular"), ("svelte", "svelte"), ("vue", "vue"), ("react", "react"),
]
DOTNET_STACKS = [("Avalonia", "avalonia"), ("Uno.", "uno"), ("Microsoft.WindowsAppSDK", "winui"),
                 ("<UseWPF>true", "wpf"), ("Microsoft.UI.Xaml", "winui"), ("UAP", "uwp")]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="ignore")
    except OSError:
        return ""


def _files(root: Path, suffix: str) -> list[Path]:
    """Files ending in `suffix` below root, never entering dependency, build or hidden folders."""
    out = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        out += [Path(dirpath, f) for f in files if f.endswith(suffix) or f.startswith(suffix)]
    return out


def detect(root: Path) -> list[str]:
    found: list[str] = []
    try:
        pkg = json.loads(_read(root / "package.json") or "{}")
    except json.JSONDecodeError:
        pkg = {}
    deps: dict = {}
    for key in ("dependencies", "devDependencies"):
        if isinstance(pkg, dict) and isinstance(pkg.get(key), dict):
            deps.update(pkg[key])
    found += [stack for dep, stack in JS_STACKS if dep in deps][:1]
    if (root / "pubspec.yaml").is_file():
        found.append("flutter")
    if (root / "Package.swift").is_file() or list(root.glob("*.xcodeproj")):
        found.append("swiftui")
    if "laravel/framework" in _read(root / "composer.json"):
        found.append("laravel")
    gradle = "".join(_read(p) for p in _files(root, "build.gradle"))
    if re.search(r"compose", gradle, re.I):
        found.append("jetpack-compose")
    if re.search(r"org\.openjfx", gradle + _read(root / "pom.xml")):
        found.append("javafx")
    csproj = "".join(_read(p) for p in _files(root, ".csproj"))
    found += [stack for marker, stack in DOTNET_STACKS if marker in csproj][:1]
    if (root / "components.json").is_file():
        found.append("shadcn")
    if "tailwindcss" in deps and not found:
        found.append("html-tailwind")
    if "three" in deps:
        found.append("threejs")
    return found or ["unknown"]


if __name__ == "__main__":
    print("\n".join(detect(Path(sys.argv[1] if len(sys.argv) > 1 else "."))))
