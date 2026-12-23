"""按收盘日首次留存前瞻观察。独立文件，不接触模拟委托。"""
from datetime import date
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def path(root: Path, day: str) -> Path:
    """按规范日期定位，拒绝不完整的日期。"""
    return root / "attention-pairs-v1" / (date.fromisoformat(day).isoformat() + ".json")


def publish(root: Path, day: str, payload: bytes) -> bool:
    """先完整写入再原子发布，重复更新或并发任务均不可覆盖首份。"""
    target = path(root, day)
    target.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        except Exception:
            tmp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        os.link(name, target)
        return True
    except FileExistsError:
        return False
    finally:
        name.unlink(missing_ok=True)
