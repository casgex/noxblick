import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from contextlib import redirect_stderr, redirect_stdout

from noxblick.cli import main


class Cli(TestCase):
    def call(self, argv, run_return=0):
        with patch("noxblick.cli.read_all", return_value=[]) as reader, \
                patch("noxblick.cli.run", return_value=run_return) as runner, \
                redirect_stdout(io.StringIO()):
            result = main(argv)
        return result, reader, runner

    def test_no_command(self):
        result, reader, runner = self.call([])
        runner.assert_not_called()
        self.assertEqual(result, 0)

    def test_commands(self):
        for argv, command, ids, full in [
                (["approve"], "approve", [], False),
                (["approve", "a.b", "c.d"], "approve", ["a.b", "c.d"], False),
                (["changes"], "changes", [], False),
                (["changes", "--all"], "changes", [], True),
                (["--all", "changes"], "changes", [], True)]:
            with self.subTest(argv=argv):
                with TemporaryDirectory() as tmp:
                    _, _, runner = self.call(["--home", tmp, *argv])
                    call = runner.call_args
                    self.assertEqual(call.args[:2], (command, ids))
                    self.assertEqual(call.args[4], full)

    def test_home_file(self):
        with TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(tmp) / "elsewhere")}):
                _, _, runner = self.call(["--home", tmp, "approve"])
            self.assertEqual(runner.call_args.args[3],
                             Path(tmp) / ".local/share/noxblick/approved.json")

    def test_xdg_data_home(self):
        with TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"HOME": tmp, "XDG_DATA_HOME": str(Path(tmp) / "data")}):
                _, _, runner = self.call(["approve"])
            self.assertEqual(runner.call_args.args[3],
                             Path(tmp) / "data/noxblick/approved.json")
            with patch.dict(os.environ, {"HOME": tmp, "XDG_DATA_HOME": "relative/data"}):
                _, _, runner = self.call(["approve"])
            self.assertEqual(runner.call_args.args[3],
                             Path(tmp) / ".local/share/noxblick/approved.json")

    def test_bad_args(self):
        for argv in (["changes", "a.b"], ["bogus"]):
            with self.subTest(argv=argv):
                with patch("noxblick.cli.read_all") as reader, \
                        redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    main(argv)
                self.assertEqual(caught.exception.code, 2)
                reader.assert_not_called()

    def test_return_value(self):
        result, _, runner = self.call(["approve"], run_return=3)
        self.assertEqual(result, 3)
        self.assertEqual(runner.return_value, 3)
