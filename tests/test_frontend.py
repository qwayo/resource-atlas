"""通过 unittest 运行前端收藏状态回归测试。"""

from pathlib import Path
import shutil
import subprocess
import unittest


class FrontendTests(unittest.TestCase):
    def test_favorite_state(self):
        node = shutil.which("node")
        if node is None:
            self.fail("前端收藏测试依赖 Node.js，请安装 Node.js 并将 node 加入 PATH。")

        result = subprocess.run(
            [node, "--test", "tests/test_favorite_state.mjs"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")


if __name__ == "__main__":
    unittest.main()
