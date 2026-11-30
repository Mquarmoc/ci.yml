"""GATE-020: exact-tree Python lint evidence for prooft pushes."""

from pathlib import Path, PurePosixPath

from ci_lint.attestations import VALID, VERSION, Definition, GateDef, load_definition, verify_commit
from ci_lint.finding import Finding
from ci_lint.proc import run_captured

RULE = "GATE-020"
PYTHON_LINT = GateDef("python/all/lint", "py-static")
PYTHON_UNCHANGED = GateDef("python/all/unchanged", "py-static")
CONFIG_NAMES = frozenset({
    "pyproject.toml", ".pylintrc", "pylintrc", "ruff.toml", ".ruff.toml",
    "mypy.ini", ".mypy.ini", "setup.cfg", ".flake8", ".isort.cfg",
})


def python_input(path: str) -> bool:
    name = PurePosixPath(path)
    return (
        name.suffix in {".py", ".pyi"}
        or name.name in CONFIG_NAMES
        or path == "ci/py-lint-baseline.json"
    )


def python_changed(repo: Path, base: str, head: str) -> bool:
    diff = run_captured(["git", "diff", "--name-only", "-z", "--no-renames", f"{base}...{head}", "--"], cwd=repo)
    if not diff.ok:
        raise ValueError(f"[{RULE}] cannot compare the PR head with its merge base: {diff.stderr.strip()}")
    return any(python_input(path) for path in diff.stdout.split("\0") if path)


def require_python_attestation(repo: Path, base: str, head: str) -> str | None:
    """Return the same-repository admission error, if Python changed."""
    if not python_changed(repo, base, head):
        return None
    definition = Definition(VERSION, (PYTHON_LINT,), (), RULE)
    result = verify_commit(repo, head, definition, max_age_hours={})
    relevant = [status.state for status in result.statuses if status.gate == PYTHON_LINT.path]
    if relevant == [VALID] and not result.malformed:
        return None
    return f"[{RULE}] Python inputs changed: run ./push to attest {PYTHON_LINT.path} for this exact head"


def check_gate_020(repo: Path) -> list[Finding]:
    if not (repo / "push").is_file():
        return []
    paths = run_captured(["git", "ls-files", "-z", "--", "*.py", "*.pyi"], cwd=repo)
    if not paths.ok or not paths.stdout:
        return []
    loaded = load_definition(repo)
    actual = loaded.definition.gate(PYTHON_LINT.path) if loaded and loaded.definition else None
    if actual == PYTHON_LINT:
        return []
    return [Finding(
        rule=RULE, path="ci-attestations.yml",
        message="a prooft push for tracked Python sources must declare exact-tree Python lint evidence",
        fix="declare python/all/lint for lane py-static and record it after the Python lint suite passes",
    )]
