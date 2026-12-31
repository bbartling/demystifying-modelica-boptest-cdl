"""CLI and selection tests for the repository-root lesson runner.

The tests use the real labs/ tree for discovery and a temporary tree where
they need a lesson that does not exist in the course. They never start
EnergyPlus, OpenStudio, or OpenModelica.
"""
import io
from unittest.mock import patch
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

sys.path.insert(0, str(COURSE))

import run_all  # noqa: E402

NF_LESSON = (LABS / "tutorial10" / "run_all.py").is_file()


def installed_numbers(numbers):
    return [n for n in numbers if n != 10 or NF_LESSON]


class PlaceholderStatusTests(unittest.TestCase):
    def test_placeholder_lessons_report_skip_on_success(self):
        lessons = [x for x in run_all.discover_lessons(run_all.LABS) if x.number in (8, 9)]
        self.assertEqual(len(lessons), 2)
        # The marker file is what an earlier run left; without this the result depends on the order of the tests.
        with redirect_stdout(io.StringIO()), patch.object(run_all, "lesson_reported_skip", return_value=True):
            results = run_all.execute(
                lessons, skip=None, only=None, dry_run=False, runner=lambda _: 0, continue_on_error=True
            )
        self.assertEqual([r.status for r in results], ["PASS", "SKIP"])


class TokenTests(unittest.TestCase):
    def test_numeric_and_named_forms_match_the_same_lesson(self):
        samples = (
            "2",
            "02",
            "tutorial02",
            "tutorial2",
            "lesson2",
            "lesson02",
            "Lesson 2",
            "LESSON02",
            "labs/tutorial02",
            "labs/tutorial02/run_all.py",
            r"labs\tutorial02\run_all.py",
        )
        for token in samples:
            with self.subTest(token=token):
                self.assertEqual(run_all.token_to_number(token), 2)

    def test_lesson_zero_keeps_its_number(self):
        self.assertEqual(run_all.token_to_number("0"), 0)
        self.assertEqual(run_all.token_to_number("tutorial00"), 0)
        self.assertEqual(run_all.token_to_number("lesson0"), 0)

    def test_unknown_text_is_rejected(self):
        for token in ("", "tutorial", "lesson", "not-a-lesson", "run_all.py"):
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    run_all.token_to_number(token)


class DiscoverTests(unittest.TestCase):
    def test_real_labs_are_numeric_and_point_at_each_runner(self):
        lessons = run_all.discover_lessons(LABS)
        self.assertEqual(
            [lesson.key for lesson in lessons],
            [key for key in [
                "tutorial00",
                "tutorial01",
                "tutorial02",
                "tutorial03",
                "tutorial04",
                "tutorial05",
                "tutorial06",
                "tutorial07",
                "tutorial08",
                "tutorial09",
                "tutorial10",
                "tutorial12",
                "tutorial14",
                "tutorial15",
            ] if key != "tutorial10" or NF_LESSON],
        )
        for lesson in lessons:
            self.assertEqual(lesson.script.name, "run_all.py")
            self.assertEqual(lesson.directory, lesson.script.parent)
            self.assertTrue(lesson.script.is_file())
        by_key = {lesson.key: lesson for lesson in lessons}
        self.assertFalse(by_key["tutorial00"].optional)
        self.assertFalse(by_key["tutorial03"].optional)
        self.assertTrue(by_key["tutorial08"].optional)
        self.assertTrue(by_key["tutorial09"].optional)
        self.assertIn("build_viewer.py", by_key["tutorial05"].not_invoked)
        self.assertIn("build_webgl.py", by_key["tutorial05"].not_invoked)
        self.assertIn("flask_app.py", by_key["tutorial05"].not_invoked)
        self.assertIn("csharp_probe", by_key["tutorial05"].not_invoked)
        self.assertIn("generate_bog.py", by_key["tutorial04"].not_invoked)
        self.assertIn("normal_hook.js", by_key["tutorial04"].not_invoked)

    def test_discovery_sorts_numerically_and_ignores_folders_without_a_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            labs = Path(tmp)
            (labs / "tutorial10").mkdir()
            (labs / "tutorial10" / "run_all.py").write_text("print('ten')\n", encoding="utf-8")
            (labs / "tutorial2").mkdir()
            (labs / "tutorial2" / "run_all.py").write_text("print('two')\n", encoding="utf-8")
            (labs / "notes").mkdir()
            (labs / "notes" / "run_all.py").write_text("print('nope')\n", encoding="utf-8")
            (labs / "tutorial01").mkdir()
            lessons = run_all.discover_lessons(labs)
        self.assertEqual([lesson.number for lesson in lessons], [2, 10])
        self.assertEqual([lesson.key for lesson in lessons], ["tutorial2", "tutorial10"])


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.lessons = run_all.discover_lessons(LABS)

    def test_skip_forms_remove_the_same_lessons(self):
        forms = (
            ["2", "3"],
            ["02", "03"],
            ["tutorial02", "tutorial03"],
            ["tutorial2", "lesson3"],
            ["2,3"],
            ["2", "lesson03"],
        )
        for tokens in forms:
            with self.subTest(tokens=tokens):
                chosen, skipped = run_all.select_lessons(self.lessons, skip=tokens, only=[])
                self.assertEqual([lesson.number for lesson in chosen], installed_numbers([0, 1, 4, 5, 6, 7, 8, 9, 10, 12, 14, 15]))
                self.assertEqual([lesson.number for lesson in skipped], [2, 3])

    def test_only_keeps_the_requested_lessons_in_course_order(self):
        chosen, skipped = run_all.select_lessons(
            self.lessons, skip=[], only=["lesson4", "0"]
        )
        self.assertEqual([lesson.number for lesson in chosen], [0, 4])
        self.assertEqual([lesson.number for lesson in skipped], installed_numbers([1, 2, 3, 5, 6, 7, 8, 9, 10, 12, 14, 15]))

    def test_skip_and_only_together_are_rejected(self):
        with self.assertRaises(ValueError):
            run_all.select_lessons(self.lessons, skip=["1"], only=["2"])

    def test_unknown_lesson_names_a_real_lesson(self):
        with self.assertRaises(ValueError) as caught:
            run_all.select_lessons(self.lessons, skip=["not-a-lesson"], only=[])
        self.assertIn("not-a-lesson", str(caught.exception))
        self.assertIn("tutorial00", str(caught.exception))

        with self.assertRaises(ValueError) as missing:
            run_all.select_lessons(self.lessons, skip=["99"], only=[])
        self.assertIn("99", str(missing.exception))


class ParseArgsTests(unittest.TestCase):
    def test_repeated_flags_and_commas_flatten(self):
        args = run_all.parse_args(["--skip", "2,3", "--skip", "lesson4", "--dry-run"])
        self.assertEqual(run_all.flatten_selectors(args.skip), ["2", "3", "lesson4"])
        self.assertTrue(args.dry_run)
        self.assertFalse(args.continue_on_error)

    def test_only_and_continue_on_error(self):
        args = run_all.parse_args(["--only", "tutorial00", "--continue-on-error"])
        self.assertEqual(run_all.flatten_selectors(args.only), ["tutorial00"])
        self.assertTrue(args.continue_on_error)
        self.assertEqual(args.skip, [])

    def test_smoke_flag(self):
        args = run_all.parse_args(["--smoke"])
        self.assertTrue(args.smoke)

    def test_resolve_tool_returns_which_path_for_subprocess(self):
        from unittest import mock
        with mock.patch.object(run_all.shutil, "which", return_value=r"C:\nodejs\npm.cmd"):
            self.assertEqual(run_all._resolve_tool("npm"), r"C:\nodejs\npm.cmd")


class ExecuteTests(unittest.TestCase):
    def setUp(self):
        self.lessons = run_all.discover_lessons(LABS)

    def test_dry_run_prints_interpreter_script_and_cwd_without_calling_runner(self):
        called = []

        def runner(lesson):
            called.append(lesson.key)
            return 0

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            results = run_all.execute(
                self.lessons,
                skip=["2", "3"],
                only=[],
                dry_run=True,
                continue_on_error=False,
                runner=runner,
            )
        self.assertEqual(called, [])
        by_status = {result.lesson.key: result.status for result in results}
        self.assertEqual(by_status["tutorial00"], "DRY-RUN")
        self.assertEqual(by_status["tutorial02"], "SKIP")
        self.assertEqual(by_status["tutorial03"], "SKIP")
        self.assertIn("DRY-RUN tutorial00", buffer.getvalue())

    def test_failure_stops_later_lessons_unless_continue_on_error(self):
        seen = []

        def runner(lesson):
            seen.append(lesson.key)
            return 1 if lesson.number == 1 else 0

        results = run_all.execute(
            self.lessons,
            skip=[],
            only=["0", "1", "2"],
            dry_run=False,
            continue_on_error=False,
            runner=runner,
        )
        self.assertEqual(seen, ["tutorial00", "tutorial01"])
        by_status = {result.lesson.key: result.status for result in results}
        self.assertEqual(by_status["tutorial00"], "PASS")
        self.assertEqual(by_status["tutorial01"], "FAIL")
        self.assertEqual(by_status["tutorial02"], "NOT-RUN")

    def test_continue_on_error_runs_later_lessons(self):
        seen = []

        def runner(lesson):
            seen.append(lesson.key)
            return 1 if lesson.number == 0 else 0

        results = run_all.execute(
            self.lessons,
            skip=[],
            only=["0", "1"],
            dry_run=False,
            continue_on_error=True,
            runner=runner,
        )
        self.assertEqual(seen, ["tutorial00", "tutorial01"])
        by_status = {result.lesson.key: result.status for result in results}
        self.assertEqual(by_status["tutorial00"], "FAIL")
        self.assertEqual(by_status["tutorial01"], "PASS")


class DefaultRunnerTests(unittest.TestCase):
    def test_default_runner_uses_this_interpreter_and_lesson_cwd(self):
        lessons = run_all.discover_lessons(LABS)
        lesson = lessons[0]
        captured = {}

        def fake_run(command, cwd=None, **kwargs):
            captured["command"] = command
            captured["cwd"] = cwd

            class Completed:
                returncode = 0

            return Completed()

        original = run_all.subprocess.run
        run_all.subprocess.run = fake_run
        try:
            code = run_all.default_runner(lesson)
        finally:
            run_all.subprocess.run = original
        self.assertEqual(code, 0)
        self.assertEqual(captured["command"], [sys.executable, str(lesson.script)])
        self.assertEqual(captured["cwd"], lesson.directory)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(COURSE / "run_all.py"), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_list_names_lessons_paths_and_optional_scripts(self):
        completed = self.run_cli("--list")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for key in (
            "tutorial00",
            "tutorial01",
            "tutorial02",
            "tutorial03",
            "tutorial04",
            "tutorial05",
            "tutorial06",
            "tutorial07",
            "tutorial08",
            "tutorial09",
        ):
            self.assertIn(key, completed.stdout)
            self.assertIn(str(LABS / key / "run_all.py"), completed.stdout)
        self.assertIn("optional", completed.stdout.lower())
        self.assertIn("build_viewer.py", completed.stdout)
        self.assertIn("generate_bog.py", completed.stdout)

    def test_smoke_dry_run_only_lessons_0_through_5(self):
        completed = self.run_cli("--smoke", "--dry-run")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for key in (
            "tutorial00",
            "tutorial01",
            "tutorial02",
            "tutorial03",
            "tutorial04",
            "tutorial05",
        ):
            self.assertIn(key, completed.stdout)
        self.assertNotIn(str(LABS / "tutorial06" / "run_all.py"), completed.stdout)
        self.assertNotIn(str(LABS / "tutorial07" / "run_all.py"), completed.stdout)
        self.assertIn("SKIP", completed.stdout)

    def test_dry_run_prints_commands_and_returns_quickly(self):
        completed = self.run_cli("--dry-run", "--skip", "2", "3")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(sys.executable, completed.stdout)
        self.assertIn(str(LABS / "tutorial00" / "run_all.py"), completed.stdout)
        self.assertIn(str(LABS / "tutorial00"), completed.stdout)
        self.assertNotIn(str(LABS / "tutorial02" / "run_all.py"), completed.stdout)
        self.assertIn("SKIP", completed.stdout)
        self.assertIn("DRY-RUN", completed.stdout)

    def test_skip_and_only_together_exit_nonzero(self):
        completed = self.run_cli("--skip", "2", "--only", "3")
        self.assertEqual(completed.returncode, 2, completed.stdout)
        self.assertIn("not both", completed.stderr)

    def test_invalid_lesson_exits_nonzero(self):
        completed = self.run_cli("--skip", "not-a-lesson")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("not-a-lesson", completed.stderr)
        self.assertIn("tutorial00", completed.stderr)

    def test_help_mentions_skip_and_continue(self):
        completed = self.run_cli("--help")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("--skip", completed.stdout)
        self.assertIn("--only", completed.stdout)
        self.assertIn("--smoke", completed.stdout)
        self.assertIn("--list", completed.stdout)
        self.assertIn("--dry-run", completed.stdout)
        self.assertIn("--continue-on-error", completed.stdout)


class MainTests(unittest.TestCase):
    def test_main_list_returns_zero(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_all.main(["--list"])
        self.assertEqual(code, 0)
        self.assertIn("tutorial04", buffer.getvalue())

    def test_main_invalid_writes_stderr_and_returns_two(self):
        error = io.StringIO()
        with redirect_stderr(error):
            code = run_all.main(["--only", "lesson99"])
        self.assertEqual(code, 2)
        self.assertIn("lesson99", error.getvalue())

    def test_main_dry_run_only_reports_one_command(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_all.main(["--only", "tutorial2", "--dry-run"])
        self.assertEqual(code, 0)
        text = buffer.getvalue()
        self.assertEqual(text.count("run_all.py"), 1)
        self.assertIn("tutorial02", text)


if __name__ == "__main__":
    unittest.main()
