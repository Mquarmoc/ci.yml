"""`CI_LINT_GATE_REMOTE=<host>` delegates `local-gate run` to gh-runner's
remote-gate.py (forge-ci/gh-runner#344)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ci_lint.cli import main
from ci_lint.local_gate import RunOutcome


class RemoteOptInTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.tool = self.tmp / "gh-runner" / "scripts" / "remote-gate.py"
        self.tool.parent.mkdir(parents=True)
        self.tool.write_text("# fake\n")
        self.config = patch("ci_lint.local_gate_cli._config", return_value=object())
        self.config.start()
        self.addCleanup(self.config.stop)

    def run_cli(self, env: dict[str, str], *extra: str) -> tuple[int, object, object]:
        clean = {k: v for k, v in os.environ.items() if not k.startswith("CI_LINT_GATE_REMOTE")}
        with (
            patch.dict(os.environ, {**clean, **env}, clear=True),
            patch("ci_lint.local_gate_cli.subprocess.run",
                  return_value=subprocess.CompletedProcess([], 0)) as run,
            patch("ci_lint.local_gate_cli.run_gate", return_value=RunOutcome(0, "passed")) as gate,
        ):
            code = main(["local-gate", "run", "--repo", str(self.repo), *extra])
        return code, run, gate

    def test_unset_runs_locally(self) -> None:
        for env in ({}, {"CI_LINT_GATE_REMOTE": ""}, {"CI_LINT_GATE_REMOTE": "local"}):
            with self.subTest(env=env):
                code, run, gate = self.run_cli(env)
                self.assertEqual(code, 0)
                gate.assert_called_once()
                run.assert_not_called()

    def test_host_delegates_to_sibling_gh_runner_without_recursion(self) -> None:
        code, run, gate = self.run_cli({"CI_LINT_GATE_REMOTE": "dell-jw22zc3"})
        self.assertEqual(code, 0)
        gate.assert_not_called()
        argv = run.call_args.args[0]
        self.assertEqual(argv, ["uv", "run", "--no-project", "python", str(self.tool),
                                "dell-jw22zc3", str(self.repo.resolve())])
        self.assertNotIn("CI_LINT_GATE_REMOTE", run.call_args.kwargs["env"])

    def test_explicit_tool_path_and_failure_exit(self) -> None:
        other = self.tmp / "elsewhere.py"
        other.write_text("# fake\n")
        env = {"CI_LINT_GATE_REMOTE": "dell-jw22zc3", "CI_LINT_GATE_REMOTE_TOOL": str(other)}
        with (
            patch.dict(os.environ, env),
            patch("ci_lint.local_gate_cli.subprocess.run",
                  return_value=subprocess.CompletedProcess([], 7)) as run,
        ):
            code = main(["local-gate", "run", "--repo", str(self.repo)])
        self.assertEqual(code, 1)
        self.assertEqual(run.call_args.args[0][4], str(other))

    def test_missing_tool_and_unsupported_flags_are_usage_errors(self) -> None:
        code, run, gate = self.run_cli({"CI_LINT_GATE_REMOTE": "dell-jw22zc3",
                                        "CI_LINT_GATE_REMOTE_TOOL": str(self.tmp / "absent.py")})
        self.assertEqual(code, 2)
        run.assert_not_called()
        gate.assert_not_called()
        code, run, gate = self.run_cli({"CI_LINT_GATE_REMOTE": "dell-jw22zc3"}, "--no-cache")
        self.assertEqual(code, 2)
        run.assert_not_called()
        gate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
