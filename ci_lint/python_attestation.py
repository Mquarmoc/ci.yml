"""GATE-020: exact-tree Python lint evidence for prooft pushes."""

from pathlib import Path, PurePosixPath

from ci_lint.attestations import VALID, VERSION, Definition, GateDef, load_definition, verify_commit
from ci_lint.finding import Finding
from ci_lint.proc import run_captured

RULE = "GATE-020"
PYTHON_LINT = tuple(
    GateDef(f"python/all/{check}", "py-static")
    for check in ("basedpyright", "ruff-check", "ruff-format")
)
PYTHON_UNCHANGED = GateDef("python/all/unchanged", "py-static")
CONFIG_NAMES = frozenset({
    "pyproject.toml", "pyrightconfig.json", "ruff.toml", ".ruff.toml",
})


def python_input(path: str) -> bool:
    name = PurePosixPath(path)
    return (
        name.suffix in {".py", ".pyi"}
        or name.name in CONFIG_NAMES
        or name.as_posix().endswith(".basedpyright/baseline.json")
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
    definition = Definition(VERSION, PYTHON_LINT, (), RULE)
    result = verify_commit(repo, head, definition, max_age_hours={})
    required = {gate.path for gate in PYTHON_LINT}
    valid = {status.gate for status in result.statuses if status.state == VALID}
    if required <= valid and not result.malformed:
        return None
    return f"[{RULE}] Python inputs changed: run ./push to attest basedpyright, Ruff check (with I), and Ruff format for this exact head"


def check_gate_020(repo: Path) -> list[Finding]:
    if not (repo / "push").is_file():
        return []
    paths = run_captured(["git", "ls-files", "-z", "--", "*.py", "*.pyi"], cwd=repo)
    if not paths.ok or not paths.stdout:
        return []
    loaded = load_definition(repo)
    if loaded and loaded.definition and all(
        loaded.definition.gate(gate.path) == gate for gate in PYTHON_LINT
    ):
        return []
    return [Finding(
        rule=RULE, path="ci-attestations.yml",
        message="a prooft push for tracked Python sources must declare exact-tree Python lint evidence",
        fix="declare python/all/basedpyright, python/all/ruff-check, and python/all/ruff-format for lane py-static and record all three after the checks pass",
    )]
