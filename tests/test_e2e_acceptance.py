"""Unittest wrapper for zhiyimail v1.2 end-to-end acceptance suite."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import run_e2e_acceptance

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py工作" / "gmail_seam"))
import gmail_seam as gs  # noqa: E402


class TestZhiyimailE2E(unittest.TestCase):
    """Runs the compiled Rust core + Python hygiene/seam/shell E2E checks."""

    def test_v1_2_end_to_end_acceptance(self) -> None:
        exit_code = run_e2e_acceptance.main()
        self.assertEqual(exit_code, 0)

    def test_gmail_local_adapter_cli_help(self) -> None:
        adapter = ROOT / "adapters" / "gmail_local_adapter.py"
        for verb in ("map", "rescue", "subs", "check", "apply", "undo"):
            proc = subprocess.run(
                [sys.executable, str(adapter), verb, "--help"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"verb {verb} --help failed")

    def test_gmail_seam_jsonl_wal_disk_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wal_path = Path(tmp) / "cleanup_plan.wal.jsonl"
            lines = [
                gs.make_wal_record("h1", "m1", ["Label_Del"], ["INBOX"], "PENDING", ""),
                gs.make_wal_record("h1", "m1", ["Label_Del"], ["INBOX"], "APPLIED", ""),
                gs.make_wal_record("h1", "m2", ["Label_Spam"], ["SPAM"], "PENDING", ""),
                gs.make_wal_record("h1", "m2", ["Label_Spam"], ["SPAM"], "FAILED", "HttpError 429"),
            ]
            import json
            wal_path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            actions = gs.compute_rollback_actions(wal_path.read_text(encoding="utf-8").splitlines())
            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0]["message_id"], "m1")
            self.assertEqual(actions[0]["add_labels"], ["INBOX"])
            self.assertEqual(actions[0]["remove_labels"], ["Label_Del"])


if __name__ == "__main__":
    unittest.main()
