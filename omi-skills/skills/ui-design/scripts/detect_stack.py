"""Detect the UI stack of a project, for `search.py --stack`.

python detect_stack.py [project-root]

Prints the primary stack first, then extra stacks that also have guidance (shadcn,
html-tailwind, threejs), one per line; prints `unknown` when nothing is detectable.
"""
import json
import re
import sys
from pathlib import Path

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


def detect(root: Path) -> list[str]:
    found: list[str] = []
    try:
        pkg = json.loads(_read(root / "package.json") or "{}")
    except json.JSONDecodeError:
        pkg = {}
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})} if isinstance(pkg, dict) else {}
    found += [stack for dep, stack in JS_STACKS if dep in deps][:1]
    if (root / "pubspec.yaml").is_file():
        found.append("flutter")
    if (root / "Package.swift").is_file() or list(root.glob("*.xcodeproj")):
        found.append("swiftui")
    if "laravel/framework" in _read(root / "composer.json"):
        found.append("laravel")
    gradle = "".join(_read(p) for p in root.glob("**/build.gradle*") if "node_modules" not in p.parts)
    if re.search(r"compose", gradle, re.I):
        found.append("jetpack-compose")
    if re.search(r"org\.openjfx", gradle + _read(root / "pom.xml")):
        found.append("javafx")
    csproj = "".join(_read(p) for p in root.glob("**/*.csproj") if not {"bin", "obj"} & set(p.parts))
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
