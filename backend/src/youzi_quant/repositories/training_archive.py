"""保留本机训练证据。相同内容只保留一次，旧版本永不覆盖。"""
import gzip
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory


def archive(root: Path, payload: bytes, cutoff: str) -> None:
    """用内容摘要区分同一交易日的多轮模型与失败组。"""
    directory = root / "training-history"
    directory.mkdir(exist_ok=True)
    digest = hashlib.sha256(payload).hexdigest()
    target = directory / f"{cutoff}-{digest}.json.gz"
    if target.exists():
        return
    with TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / "model.gz"
        path.write_bytes(gzip.compress(payload, compresslevel=3))
        path.replace(target)
