"""本机多进程互斥。接口线程取得任务锁，后台任务可能在另一线程释放。"""
from pathlib import Path

from filelock import FileLock, Timeout


class TaskLock:
    def __init__(self, path: Path):
        self.path = path
        self._owner: FileLock | None = None

    def acquire(self, blocking: bool = True) -> bool:
        # 每次单独创建锁，避免同一进程中的并发请求被识别为可重入。
        lock = FileLock(self.path, thread_local=False)
        try:
            lock.acquire(blocking=blocking)
        except Timeout:
            return False
        self._owner = lock
        return True

    def release(self) -> None:
        lock = self._owner
        if lock is None:
            raise RuntimeError("当前进程没有取得任务锁")
        self._owner = None
        lock.release()

    def locked(self) -> bool:
        return self._owner is not None

    def __enter__(self) -> "TaskLock":
        self.acquire()
        return self

    def __exit__(self, *args: object) -> None:
        self.release()
