"""Unittest wrapper for zhiyimail v1.1 end-to-end acceptance suite."""

import unittest

import run_e2e_acceptance


class TestZhiyimailE2E(unittest.TestCase):
    """Runs the compiled Rust core + Python hygiene/shell E2E checks."""

    def test_v1_1_end_to_end_acceptance(self) -> None:
        exit_code = run_e2e_acceptance.main()
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
