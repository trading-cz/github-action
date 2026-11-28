"""Unit tests for the cross-repo workflow reference checker."""

import importlib.util
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "check_workflow_refs.py"
MODULE_SPEC = importlib.util.spec_from_file_location("check_workflow_refs", SCRIPT_PATH)
if MODULE_SPEC is None or MODULE_SPEC.loader is None:
    raise RuntimeError(f"Unable to load {SCRIPT_PATH}")
CHECKER = importlib.util.module_from_spec(MODULE_SPEC)
MODULE_SPEC.loader.exec_module(CHECKER)

VALID_REF = "trading-cz/github-action/.github/workflows/python-ci.yml@main"


def gh_result(returncode: int, stderr: str) -> SimpleNamespace:
    """Fake a subprocess.CompletedProcess as returned by run_gh."""
    return SimpleNamespace(returncode=returncode, stderr=stderr)


def write_workflow(root: Path, content: str) -> None:
    workflow_dir = root / ".github" / "workflows"
    workflow_dir.mkdir(parents=True, exist_ok=True)
    (workflow_dir / "sample.yml").write_text(content, encoding="utf-8")


class ExtractionTests(TestCase):
    def test_extracts_job_and_step_level_reusable_workflow_refs_with_lines(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            write_workflow(
                root,
                "# header comment\n"
                "jobs:\n"
                "  job1:\n"
                f"    uses: {VALID_REF}\n"
                "  job2:\n"
                "    steps:\n"
                "      - uses: trading-cz/testing/.github/workflows/test-smoke.yml@main\n",
            )
            references = list(CHECKER.iter_references(root))
        self.assertEqual(
            [(path.name, line, ref) for path, line, ref in references],
            [
                ("sample.yml", 4, VALID_REF),
                ("sample.yml", 7, "trading-cz/testing/.github/workflows/test-smoke.yml@main"),
            ],
        )

    def test_ignores_comments_marketplace_actions_and_local_paths(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            write_workflow(
                root,
                "# uses: trading-cz/github-action/.github/workflows/ghost.yml@main\n"
                "jobs:\n"
                "  job1:\n"
                "    steps:\n"
                "      - uses: actions/checkout@v5\n"
                "      - uses: ./.github/actions/local-action\n"
                f"      - uses: {VALID_REF} # inline comment\n",
            )
            references = list(CHECKER.iter_references(root))
        self.assertEqual(
            [(path.name, line, ref) for path, line, ref in references],
            [("sample.yml", 7, VALID_REF)],
        )

    def test_reports_nothing_without_workflows_directory(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            references = list(CHECKER.iter_references(Path(temporary_directory)))
        self.assertEqual(references, [])


class VerificationTests(TestCase):
    def test_existing_file_is_pass(self) -> None:
        with patch.object(
            CHECKER, "run_gh", return_value=gh_result(0, "")
        ) as mocked_run_gh:
            status, detail = CHECKER.check_reference(VALID_REF)
        self.assertEqual((status, detail), ("PASS", ""))
        mocked_run_gh.assert_called_once_with(
            [
                "repos/trading-cz/github-action/contents/.github/workflows/python-ci.yml?ref=main"
            ]
        )

    def test_missing_file_is_fail(self) -> None:
        with patch.object(
            CHECKER, "run_gh", return_value=gh_result(1, "HTTP 404: Not Found")
        ):
            status, detail = CHECKER.check_reference(VALID_REF)
        self.assertEqual(status, "FAIL")
        self.assertIn("not found", detail)

    def test_forbidden_is_unverified_not_fail(self) -> None:
        with patch.object(
            CHECKER, "run_gh", return_value=gh_result(1, "HTTP 403: rate limit exceeded")
        ):
            status, detail = CHECKER.check_reference(VALID_REF)
        self.assertEqual(status, "UNVERIFIED")
        self.assertIn("no access", detail)

    def test_other_error_is_reported_as_error(self) -> None:
        with patch.object(
            CHECKER, "run_gh", return_value=gh_result(1, "something else broke")
        ):
            status, _ = CHECKER.check_reference(VALID_REF)
        self.assertEqual(status, "ERROR")


class MainTests(TestCase):
    def test_main_exit_codes(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            write_workflow(root, f"jobs:\n  job1:\n    uses: {VALID_REF}\n")
            with patch.object(
                CHECKER, "run_gh", return_value=gh_result(0, "")
            ):
                self.assertEqual(CHECKER.main([str(root)]), 0)
            with patch.object(
                CHECKER, "run_gh", return_value=gh_result(1, "HTTP 404: Not Found")
            ):
                self.assertEqual(CHECKER.main([str(root)]), 1)


if __name__ == "__main__":
    import unittest

    unittest.main()
