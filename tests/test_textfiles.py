"""THE FILE LEAF (textfiles): the touches of the disk that deciders used to spell inline -- an append, a parent directory,
a glob, a read, a modification time, a file test, a removal, a change of directory -- each pinned on a real temp directory."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (the hermetic harness before any agentctl import)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
from agentctl.textfiles import (  # noqa: E402
    append_text, change_directory, ensure_parent, glob_paths, is_file, mtime_of, read_text, remove_file)


class TextFilesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)

    def test_append_makes_the_file_then_adds_to_its_end(self):
        path = os.path.join(self.root, "log")
        append_text(path, "one\n")
        append_text(path, "two\n")
        self.assertEqual(read_text(path), "one\ntwo\n")

    def test_append_to_a_missing_directory_is_the_callers_oserror(self):
        with self.assertRaises(OSError):
            append_text(os.path.join(self.root, "none", "log"), "x")

    def test_ensure_parent_makes_the_directories_a_path_lies_in_and_is_repeatable(self):
        path = os.path.join(self.root, "a", "b", "file.json")
        ensure_parent(path)
        ensure_parent(path)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "a", "b")))
        self.assertFalse(os.path.exists(path))

    def test_glob_paths_lists_the_matches_and_nothing_for_none(self):
        for name in ("w-1.json", "w-2.json", "other.txt"):
            append_text(os.path.join(self.root, name), "{}")
        self.assertEqual(sorted(glob_paths(os.path.join(self.root, "w-*.json"))),
                         [os.path.join(self.root, "w-1.json"), os.path.join(self.root, "w-2.json")])
        self.assertEqual(glob_paths(os.path.join(self.root, "none-*")), [])

    def test_mtime_of_is_the_files_and_a_missing_file_raises(self):
        path = os.path.join(self.root, "f")
        append_text(path, "x")
        os.utime(path, (1000, 2000))
        self.assertEqual(mtime_of(path), 2000)
        with self.assertRaises(OSError):
            mtime_of(os.path.join(self.root, "missing"))

    def test_is_file_is_true_for_a_file_only(self):
        path = os.path.join(self.root, "f")
        append_text(path, "x")
        self.assertTrue(is_file(path))
        self.assertFalse(is_file(self.root))
        self.assertFalse(is_file(os.path.join(self.root, "missing")))

    def test_remove_file_removes_it_and_a_missing_file_raises(self):
        path = os.path.join(self.root, "f")
        append_text(path, "x")
        remove_file(path)
        self.assertFalse(os.path.exists(path))
        with self.assertRaises(OSError):
            remove_file(path)

    def test_change_directory_moves_the_process_and_a_missing_one_raises(self):
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        change_directory(self.root)
        self.assertEqual(os.path.realpath(os.getcwd()), self.root)
        with self.assertRaises(OSError):
            change_directory(os.path.join(self.root, "missing"))


if __name__ == "__main__":
    unittest.main()
