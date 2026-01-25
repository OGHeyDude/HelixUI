import unittest
from unittest.mock import patch, MagicMock
from orchestrator.runners.runtime_check import RuntimeChecker, RuntimeCheckError

class TestRuntimeChecker(unittest.TestCase):

    def setUp(self):
        # Clear lru_cache before each test to ensure fresh checks
        RuntimeChecker.check_node.cache_clear()
        RuntimeChecker.check_npm.cache_clear()
        RuntimeChecker.check_npx.cache_clear()
        RuntimeChecker.check_vitest.cache_clear()

    @patch("shutil.which")
    def test_check_node_success(self, mock_which):
        mock_which.return_value = "/usr/bin/node"
        self.assertEqual(RuntimeChecker.check_node(), "/usr/bin/node")

    @patch("shutil.which")
    def test_check_node_failure(self, mock_which):
        mock_which.return_value = None
        with self.assertRaises(RuntimeCheckError):
            RuntimeChecker.check_node()

    @patch("shutil.which")
    def test_check_npm_success(self, mock_which):
        mock_which.return_value = "/usr/bin/npm"
        self.assertEqual(RuntimeChecker.check_npm(), "/usr/bin/npm")

    @patch("shutil.which")
    def test_check_npx_success(self, mock_which):
        mock_which.return_value = "/usr/bin/npx"
        self.assertEqual(RuntimeChecker.check_npx(), "/usr/bin/npx")

    @patch("subprocess.run")
    @patch("shutil.which")
    def test_check_vitest_success(self, mock_which, mock_run):
        mock_which.return_value = "/usr/bin/npx"
        mock_run.return_value = MagicMock(stdout="vitest/1.0.0 linux-x64 node-v20.0.0\n", returncode=0)
        self.assertIn("vitest", RuntimeChecker.check_vitest())

    @patch("subprocess.run")
    @patch("shutil.which")
    def test_check_vitest_failure(self, mock_which, mock_run):
        mock_which.return_value = "/usr/bin/npx"
        mock_run.side_effect = Exception("not found")
        with self.assertRaises(RuntimeCheckError):
            RuntimeChecker.check_vitest()

if __name__ == "__main__":
    unittest.main()