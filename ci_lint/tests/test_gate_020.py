"""Exact-tree Python lint admission for a changed PR."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ci_lint.attestations import make
from ci_lint.proc import run_captured
from ci_lint.python_attestation import check_gate_020, python_changed, require_python_attestation

STANDARD_GATES = ("python/all/basedpyright", "python/all/ruff-check", "python/all/ruff-format")


class PythonAttestationTests(TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.test")
        self.base = self.commit("app.py", "x = 1\n")

    def git(self, *args: str) -> str:
        result = run_captured(["git", *args], cwd=self.root)
        self.assertTrue(result.ok, result.stderr)
        return result.stdout.strip()

    def commit(self, path: str, content: str) -> str:
        (self.root / path).write_text(content, encoding="utf-8")
        self.git("add", path)
        self.git("commit", "-qm", path)
        return self.git("rev-parse", "HEAD")

    def stamp(self, gate: str = "python/all/lint", lane: str = "py-static") -> str:
        proof = make(
            gate, tree=self.git("rev-parse", "HEAD^{tree}"), parents=(self.base,),
            lane=lane, key="", via="run", secs=1,
        )
        self.git("commit", "--amend", "-qm", f"Python change\n\n{proof.trailer()}")
        return self.git("rev-parse", "HEAD")

    def test_python_change_needs_exact_proof_and_cannot_claim_unchanged(self) -> None:
        head = self.commit("app.py", "x = 2\n")
        self.assertIn("GATE-020", require_python_attestation(self.root, self.base, head) or "")
        skipped = self.stamp("python/all/unchanged", "py-static")
        self.assertIsNotNone(require_python_attestation(self.root, self.base, skipped))
        attested = self.stamp()
        self.assertIsNotNone(require_python_attestation(self.root, self.base, attested))
        proofs = [
            make(gate, tree=self.git("rev-parse", "HEAD^{tree}"), parents=(self.base,),
                 lane="py-static", key="", via="run", secs=1).trailer()
            for gate in STANDARD_GATES
        ]
        for count in (2, 3):
            self.git("commit", "--amend", "-qm", "Python change\n\n" + "\n".join(proofs[:count]))
            error = require_python_attestation(self.root, self.base, self.git("rev-parse", "HEAD"))
            if count == 2:
                self.assertIsNotNone(error)
            else:
                self.assertIsNone(error)
        (self.root / "app.py").write_text("x = 3\n", encoding="utf-8")
        self.git("commit", "--amend", "--no-edit", "-aq")
        self.assertIsNotNone(require_python_attestation(self.root, self.base, self.git("rev-parse", "HEAD")))

    def test_unrelated_change_and_changed_configuration(self) -> None:
        docs = self.commit("README.md", "docs\n")
        self.assertFalse(python_changed(self.root, self.base, docs))
        self.assertIsNone(require_python_attestation(self.root, self.base, docs))
        lint_config = self.commit("ruff.toml", "[lint]\n")
        self.assertTrue(python_changed(self.root, self.base, lint_config))

    def test_push_contract_requires_declaration(self) -> None:
        self.commit("push", "prooft --push\n")
        self.assertEqual([finding.rule for finding in check_gate_020(self.root)], ["GATE-020"])
        self.commit("ci-attestations.yml", "version: 1\ngates:\n  python/all/lint: {lane: py-static}\n")
        self.assertEqual([finding.rule for finding in check_gate_020(self.root)], ["GATE-020"])
        self.commit("ci-attestations.yml", "version: 1\ngates:\n" + "".join(
            f"  {gate}: {{lane: py-static}}\n" for gate in STANDARD_GATES
        ))
        self.assertEqual(check_gate_020(self.root), [])
