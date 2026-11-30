"""Static evidence for the Forge CI Python lint toolchain."""

import ast
import json
import re
import shlex
import tomllib
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from ci_lint.yaml_io import YamlValue, load_yaml_file

LEGACY_TOOLS = frozenset({"black", "flake8", "isort", "mypy", "pylint", "pyright"})
LINT_TOOLS = LEGACY_TOOLS | {"basedpyright", "ruff"}
ENTRYPOINTS = frozenset({
    "ci-attestations.yml", "ci.py", "lint", "lint.py", "push", "Makefile", "justfile", "Justfile",
    "tox.ini", "noxfile.py", "package.json", "local-gate.toml",
    ".pre-commit-config.yaml", ".pre-commit-config.yml",
})
VALUE_OPTIONS = frozenset({
    "--with", "--with-editable", "--with-requirements", "--python", "-p",
    "--project", "--directory", "--group", "--only-group", "--from",
})


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def has_basedpyright_config(repo: Path) -> bool:
    tools = _toml(repo / "pyproject.toml").get("tool", {})
    if isinstance(tools, dict) and isinstance(tools.get("basedpyright"), dict):
        return True
    try:
        return isinstance(json.loads((repo / "pyrightconfig.json").read_text(encoding="utf-8")), dict)
    except (OSError, ValueError):
        return False


def _rules(options: dict, first: str, second: str) -> set[str]:
    return {
        value for key in (first, second) if isinstance(options.get(key), list)
        for value in options[key] if isinstance(value, str)
    }


def _selects_imports(options: dict) -> bool:
    selected = _rules(options, "select", "extend-select")
    ignored = _rules(options, "ignore", "extend-ignore")
    return bool({"I", "ALL"} & selected) and not {"I", "I001"} & ignored


def ruff_config(repo: Path) -> dict:
    for name in (".ruff.toml", "ruff.toml", "pyproject.toml"):
        path = repo / name
        if path.is_file():
            config = _toml(path)
            if name == "pyproject.toml":
                tools = config.get("tool", {})
                config = tools.get("ruff", {}) if isinstance(tools, dict) else {}
            lint = config.get("lint", config) if isinstance(config, dict) else {}
            return lint if isinstance(lint, dict) else {}
    return {}


def lint_command(tokens: list[str]) -> tuple[str, ...]:
    """Recognize literal invocations, excluding tool dependency arguments."""
    words = iter(tokens)
    for token in words:
        if not token or re.match(r"^[A-Za-z_][A-Za-z_0-9]*=", token):
            continue
        if token in VALUE_OPTIONS:
            next(words, None)
            continue
        if token.startswith(("-", "@")) or token in {"uv", "uvx", "run", "exec", "env", "poetry", "pipenv", "command"}:
            continue
        name = PurePosixPath(token).name
        if re.fullmatch(r"python(?:3(?:\.\d+)?)?", name):
            if next(words, None) != "-m":
                return ()
            name = next(words, "")
        if name in LINT_TOOLS:
            return (name, *words)
        return ()
    return ()


def _shell(text: str) -> Iterator[tuple[str, ...]]:
    for line in text.splitlines():
        lexer = shlex.shlex(line.lstrip().lstrip("@"), posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:
            continue
        start = 0
        for end, token in enumerate([*tokens, ";"]):
            if token and all(char in ";&|" for char in token):
                command = lint_command(tokens[start:end])
                if command:
                    yield command
                start = end + 1


def _python(text: str) -> Iterator[tuple[str, ...]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            tokens = [
                item.value if isinstance(item, ast.Constant) and isinstance(item.value, str) else ""
                for item in node.elts
            ]
            command = lint_command(tokens)
            if command:
                yield command


def _structured(node: YamlValue) -> Iterator[tuple[str, ...]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in {"run", "entry"} and isinstance(value, str):
                yield from _shell(value)
            elif key in {"run", "command"} and isinstance(value, list) and all(isinstance(word, str) for word in value):
                command = lint_command([str(word) for word in value])
                if command:
                    yield command
            elif key == "id" and isinstance(value, str) and value in LINT_TOOLS:
                yield (value,)
            else:
                yield from _structured(value)
    elif isinstance(node, list):
        for value in node:
            yield from _structured(value)


def lint_surface(path: str) -> bool:
    file = PurePosixPath(path)
    if {"tests", "fixtures", "vendor", "_vender"} & set(file.parts[:-1]):
        return False
    return (
        file.name in ENTRYPOINTS
        or path.startswith((".github/workflows/", ".github/actions/")) and file.suffix in {".yaml", ".yml"}
        or file.parts[0] in {"ci", "scripts", "tools", ".github"}
        and file.suffix == ".py" and not file.name.startswith("test") and "tests" not in file.parts
    )


def commands(path: Path) -> Iterator[tuple[str, ...]]:
    if not path.is_file() or path.is_symlink():
        return
    if path.suffix in {".yml", ".yaml"}:
        yield from _structured(load_yaml_file(path).document)
        return
    if path.name == "local-gate.toml":
        yield from _structured(_toml(path))
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.name == "package.json":
        try:
            scripts = json.loads(text).get("scripts", {})
        except (ValueError, AttributeError):
            return
        if isinstance(scripts, dict):
            for value in scripts.values():
                if isinstance(value, str):
                    yield from _shell(value)
    elif path.suffix == ".py" or text.startswith("#!") and "python" in text.splitlines()[0]:
        yield from _python(text)
    else:
        yield from _shell(text)


def ruff_import_check(command: tuple[str, ...], config: dict) -> bool:
    options = {
        match.group(1): match.group(2).split(",")
        for match in re.finditer(r"--(select|extend-select|ignore|extend-ignore)[ =]([^ ]+)", " ".join(command[2:]))
    }
    return _selects_imports({**config, **options})
