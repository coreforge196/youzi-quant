"""下载项目指定的 FREE_DATA_v0 原始行情，分片续传，核验后才发布。"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from functools import lru_cache
from pathlib import Path
import time
import urllib.error
import urllib.request
from http.client import IncompleteRead

from youzi_quant.config import DATA
URL = "https://github.com/noblechang/a-share-data/releases/download/FREE_DATA_v0/ashare_pit.duckdb"
SHA256 = "95601e2f1f5b62595a80e735a52da3a64c7446ebe7f8c984e3394b96f90e4778"
SIZE = 1001402368
CHUNK = 8 * 1024 * 1024


def complete_part(path: Path, index: int) -> bool:
    try:
        return path.stat().st_size == min(CHUNK, SIZE - index * CHUNK) and path.is_file()
    except FileNotFoundError:
        return False


@lru_cache(maxsize=8)
def verified(path: Path, modified: int, identity: int, expected: str) -> bool:
    """只为同一个文件版本复用核验结果，手动核验强制重读。"""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def history_status(root: Path) -> dict:
    """只读本地快照和可续传分片，不访问网络。"""
    dest = root / "ashare_pit.duckdb"
    if dest.is_file():
        info = dest.stat()
        passed = info.st_size == SIZE and verified(dest, info.st_mtime_ns, info.st_ino, SHA256)
        return dict(state="verified" if passed else "invalid", size=info.st_size, expected=SIZE)
    folder = root / "parts"
    count = (SIZE + CHUNK - 1) // CHUNK
    size = sum(min(CHUNK, SIZE - i * CHUNK) for i in range(count)
               if complete_part(folder / f"{i:04d}.bin", i))
    if (folder / "invalid.sha256").exists():
        return dict(state="corrupt", size=size, expected=SIZE)
    return dict(state="partial" if size else "missing", size=size, expected=SIZE)


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    """只在内存中保留本次发布文件的临时下载地址。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def release_url() -> str:
    """同一批次复用下载链接，减少重复访问发布页。"""
    opener = urllib.request.build_opener(ReleaseRedirect)
    for attempt in range(4):
        try:
            with opener.open(URL, timeout=20):
                return URL
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location", "")
            if exc.code == 302 and location.startswith("https://release-assets.githubusercontent.com/"):
                return location
        except OSError:
            pass
        time.sleep(attempt + 1)
    return URL


def fetch(root: Path, index: int, url: str) -> Path:
    """验证分片位置和长度，网络中断时保留已完成部分。"""
    path = root / "parts" / f"{index:04d}.bin"
    start = index * CHUNK
    end = min(SIZE, start + CHUNK) - 1
    if complete_part(path, index):
        return path
    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=75) as response:
                if response.headers.get("Content-Range") != f"bytes {start}-{end}/{SIZE}":
                    raise ValueError("行情分片范围不一致")
                data = response.read(CHUNK + 1)
            if len(data) != end - start + 1:
                raise ValueError("行情分片长度不一致")
            temp = path.with_suffix(".tmp")
            temp.write_bytes(data)
            temp.replace(path)
            return path
        except (OSError, ValueError, IncompleteRead):
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("未取得行情分片")


def download(root: Path = DATA) -> None:
    """拼装并校验快照，不覆盖已有行情库。"""
    dest = root / "ashare_pit.duckdb"
    if dest.exists():
        verified.cache_clear()
        if history_status(root)["state"] != "verified":
            raise ValueError("本地历史库校验失败，已保留原文件，请检查来源和完整性")
        return
    (root / "parts").mkdir(exist_ok=True, parents=True)
    count = (SIZE + CHUNK - 1) // CHUNK
    parts = [root / "parts" / f"{i:04d}.bin" for i in range(count)]
    invalid = root / "parts" / "invalid.sha256"
    # 若坏缓存完全没变，重复拼接会永远失败。仅重取本任务产生的分片，不改已有库。
    if invalid.exists():
        if all(complete_part(p, i) for i, p in enumerate(parts)):
            previous = hashlib.sha256()
            for path in parts:
                previous.update(path.read_bytes())
            if previous.hexdigest() == invalid.read_text(encoding="utf8"):
                for path in parts:
                    path.unlink()
        invalid.unlink()
    with ThreadPoolExecutor(5) as pool:
        missing = any(not complete_part(p, i) for i, p in enumerate(parts))
        url = release_url() if missing else URL
        parts = list(pool.map(lambda i: fetch(root, i, url), range(count)))
    digest = hashlib.sha256()
    temp = dest.with_suffix(".assembling")
    with temp.open("wb") as output:
        for path in parts:
            chunk = path.read_bytes()
            digest.update(chunk)
            output.write(chunk)
    if digest.hexdigest() != SHA256:
        invalid.write_text(digest.hexdigest(), encoding="utf8")
        temp.unlink(missing_ok=True)
        raise ValueError("下载分片合并后校验失败，未发布。再次下载将重新获取未修复的整组分片")
    temp.rename(dest)
    for path in parts:
        path.unlink()
    print("已核验完整行情库", dest.stat().st_size, SHA256)


if __name__ == "__main__":
    download()
