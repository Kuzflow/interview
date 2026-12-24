from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import config
from logger import RunLog


class LogTest(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.logs = Path(self.folder.name)
        folders = patch.object(config, "LOG_DIR", self.logs)
        folders.start()
        self.addCleanup(folders.stop)

    def test_task_summary(self):
        for name, success in (("建库", True), ("问答", False)):
            with patch("usage_tracker.monotonic", side_effect=[11, 42.25]):
                log = RunLog(name, 9)
                with log.phase("内部阶段") as phase:
                    log.info("输入原文")
                    log.warn("临时告警")
                    log.tool("模型调用", "参数", "输出")
                    phase["计数"] = 12
                    log.usage.record("LLM", config.CHAT_MODEL, {"prompt_tokens": 55})
                log.close(success)
            rows = log.path.read_text().splitlines()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0][11:].strip(), f"[INFO] {name} #9 开始")
            level, state = ("INFO", "完成") if success else ("ERROR", "失败")
            self.assertEqual(rows[1][11:].strip(), f"[{level}] {name} #9 {state} · 耗时 31.25 秒")

    def test_active_log_retention(self):
        with patch.object(config, "MAX_LOG_FILES", 2):
            earlier = RunLog("建库", 1)
            for number in (2, 3, 4):
                RunLog("问答", number).close(True)
            self.assertTrue(earlier.path.exists())
            earlier.close(True)
            self.assertEqual(len(list(self.logs.glob("run_*.md"))), 2)
