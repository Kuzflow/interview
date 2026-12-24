from contextlib import nullcontext
from datetime import datetime
from threading import Lock
from uuid import uuid4

import config
from usage_tracker import UsageTracker


_rotation = Lock()
_active = set()


def _trim():
    logs = sorted(config.LOG_DIR.glob("run_*.md"))
    inactive = [path for path in logs if path not in _active]
    for path in inactive[:max(0, len(logs) - config.MAX_LOG_FILES)]:
        path.unlink(missing_ok=True)


class RunLog:
    def __init__(self, kind, task_id):
        self.usage = UsageTracker()
        self.task = f"{kind} #{task_id}"
        config.LOG_DIR.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.path = config.LOG_DIR / f"run_{stamp}_{uuid4().hex[:8]}.md"
        with _rotation:
            self.path.touch(mode=0o600, exist_ok=False)
            _active.add(self.path)
            _trim()
        self._write("INFO", "开始")

    def _write(self, level, result):
        stamp = datetime.now().strftime("%H:%M:%S")
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(f"[{stamp}] [{level}] {self.task} {result}  \n")

    def phase(self, label):
        return nullcontext({})

    def info(self, *args):
        pass

    warn = tool = info

    def close(self, success):
        level, state = ("INFO", "完成") if success else ("ERROR", "失败")
        self._write(level, f"{state} · 耗时 {self.usage.elapsed():.2f} 秒")
        with _rotation:
            _active.discard(self.path)
            _trim()
