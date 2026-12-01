from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tools import jsonio


class AtomicWriteTests(unittest.TestCase):
    def test_writes_a_parent_and_leaves_no_temporary_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "doc.json"
            jsonio.write_json_atomic(path, {"a": 1})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"a": 1})
            self.assertEqual(
                sorted(p.name for p in path.parent.iterdir() if not p.name.endswith(".lock")),
                ["doc.json"],
            )

    def test_failed_replace_keeps_the_previous_document(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "doc.json"
            jsonio.write_json_atomic(path, {"version": 1})
            before = path.read_text(encoding="utf-8")
            with mock.patch.object(os, "replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    jsonio.write_json_atomic(path, {"version": 2})
            self.assertEqual(path.read_text(encoding="utf-8"), before)
            self.assertEqual(
                sorted(p.name for p in Path(tmp).iterdir() if not p.name.endswith(".lock")),
                ["doc.json"],
            )
            self.assertTrue((Path(tmp) / "doc.json.lock").is_file())

    def test_a_run_holds_one_lock_not_one_per_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "outputs" / "demo" / "runs" / "r1"
            jsonio.write_json_atomic(run / "state.json", {"a": 1})
            jsonio.write_json_atomic(run / "artifacts" / "A.json", {"b": 2})
            self.assertTrue((run / ".lock").is_file())
            self.assertFalse((run / "state.json.lock").exists())
            self.assertFalse((run / "artifacts" / "A.json.lock").exists())
            self.assertEqual(
                jsonio.lock_path_for(Path(tmp) / "config" / "demo.yaml"),
                Path(tmp) / "config" / "demo.yaml.lock",
            )

    def test_a_second_writer_times_out_instead_of_interleaving(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "doc.json"
            started = threading.Event()
            release = threading.Event()

            def hold() -> None:
                with jsonio.file_lock(path, timeout=1):
                    started.set()
                    release.wait(2)

            thread = threading.Thread(target=hold)
            thread.start()
            self.assertTrue(started.wait(2))
            try:
                with self.assertRaises(jsonio.LockTimeoutError):
                    with jsonio.file_lock(path, timeout=0.05):
                        pass
            finally:
                release.set()
                thread.join(2)

    def test_the_holding_thread_can_write_without_waiting_on_itself(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "outputs" / "demo" / "runs" / "r1" / "state.json"
            with jsonio.file_lock(path, timeout=0.2):
                with jsonio.file_lock(path, timeout=0.05):
                    jsonio.write_json_atomic(path, {"ok": True})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"ok": True})


if __name__ == "__main__":
    unittest.main()
