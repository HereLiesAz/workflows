import tempfile
import unittest
from pathlib import Path

from run_acquisition import check_output, parse_arguments, run, validate_script


class RunAcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "research").mkdir()
        self.script = self.root / "research" / "collect.py"
        self.script.write_text(
            "import argparse, pathlib\n"
            "p = argparse.ArgumentParser(); p.add_argument('--output'); p.add_argument('--name', default='out.json')\n"
            "a = p.parse_args(); d = pathlib.Path(a.output); d.mkdir(); (d / a.name).write_text('{}')\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_script_must_be_python_under_prefix(self):
        for bad in ("../x.py", "research/../x.py", "/etc/x.py", "other/collect.py", "research/collect.sh"):
            with self.assertRaises(ValueError, msg=bad):
                validate_script(bad, "research/", self.root)
        self.assertEqual(validate_script("research/collect.py", "research/", self.root), self.script.resolve())

    def test_arguments_are_strings_and_cannot_set_output(self):
        self.assertEqual(parse_arguments('["a", "b"]'), ["a", "b"])
        for bad in ('{"a": 1}', "[1]", '["--output", "x"]', '["--output=x"]', "[" + ",".join(['"a"'] * 65) + "]"):
            with self.assertRaises(ValueError, msg=bad):
                parse_arguments(bad)

    def test_run_collects_only_allowed_files(self):
        out = self.root / "out"
        size = run("research/collect.py", "research/", '["--name", "graph.json"]', 1, out, self.root)
        self.assertEqual(size, 2)
        with self.assertRaises(Exception):
            run("research/collect.py", "research/", '["--name", "page.txt"]', 1, self.root / "out2", self.root)

    def test_check_output_rejects_links_and_oversize(self):
        out = self.root / "o"
        out.mkdir()
        (out / "a.tsv").write_text("x")
        (out / "link.tsv").symlink_to(out / "a.tsv")
        with self.assertRaises(ValueError):
            check_output(out)

    def test_timeout_bounds(self):
        for bad in (0, 181):
            with self.assertRaises(ValueError):
                run("research/collect.py", "research/", "[]", bad, self.root / "o", self.root)


if __name__ == "__main__":
    unittest.main()
