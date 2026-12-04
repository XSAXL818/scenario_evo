from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]


def load_env(path=None):
    """进程环境优先；不执行 .env 中的任何代码，也不展开变量。"""
    path = Path(path) if path else ROOT / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(".env 行缺少等号")
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"请在 .env 或环境变量中填写 {name}")
    return value
