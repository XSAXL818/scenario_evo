"""实验前置检查：确认解释器、CARLA 客户端与服务端、地图与本轮要用的模型都对得上。

没有这一步，环境不对时会抛 `ImportError: DLL load failed while importing carla`，
读者无法判断是自己装错了还是文档写错了。

用法：
  python -X utf8 scripts/preflight.py                 # 检查并写 outputs/environment.json
  python -X utf8 scripts/preflight.py --check-only    # 只检查，不连服务端
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
REQUIRED_PYTHON = (3, 10)


def python_supported(version_info):
    """The vendored carla client is a cp310 extension, so any other ABI cannot load it."""
    return tuple(version_info[:2]) == REQUIRED_PYTHON


def find_carla_pyd():
    vendor = ROOT / "vendor" / "carla_1_0"
    if not vendor.is_dir():
        return None
    candidates = sorted(vendor.glob("carla*.pyd"))
    return candidates[0] if candidates else None


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "environment.json")
    args = parser.parse_args()

    report = {"schema": "environment-v1",
              "python": {"version": sys.version.split()[0],
                         "executable": sys.executable,
                         "required": ".".join(map(str, REQUIRED_PYTHON))},
              "problems": []}
    if not python_supported(sys.version_info):
        report["problems"].append(
            f"需要 Python {'.'.join(map(str, REQUIRED_PYTHON))}（vendor 里的 carla 客户端是 cp310 扩展），"
            f"当前是 {sys.version.split()[0]}；请用 "
            r"C:\SoftWare\MiniConda\envs\chat_carla\python.exe")

    pyd = find_carla_pyd()
    if pyd is None:
        report["problems"].append("找不到 vendor/carla_1_0/carla*.pyd")
    else:
        report["carla_client"] = {"file": str(pyd.relative_to(ROOT)),
                                  "sha256": sha256_of(pyd),
                                  "size": pyd.stat().st_size}

    if not args.check_only:
        from scenario_evo.bootstrap import activate
        activate()
        try:
            import carla
            client = carla.Client("127.0.0.1", int(os.environ.get("CARLA_PORT", "2100")))
            client.set_timeout(float(os.environ.get("CARLA_TIMEOUT", "20")))
            report["carla_server"] = {"version": client.get_server_version(),
                                      "map": client.get_world().get_map().name,
                                      "port": int(os.environ.get("CARLA_PORT", "2100"))}
        except Exception as error:
            report["problems"].append(f"无法连接 CARLA 服务端：{type(error).__name__}: {error}")

    model = os.environ.get("SCENARIO_EVO_MODEL")
    report["model"] = {"id": model, "note": "由 SCENARIO_EVO_MODEL 指定；未设置时使用默认路由"}
    report["ok"] = not report["problems"]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"python={report['python']['version']} (需要 {report['python']['required']})")
    if "carla_client" in report:
        print(f"carla client={report['carla_client']['file']} sha256={report['carla_client']['sha256'][:16]}...")
    if "carla_server" in report:
        print(f"server={report['carla_server']['version']} map={report['carla_server']['map']}")
    for problem in report["problems"]:
        print(f"PROBLEM: {problem}")
    print("PREFLIGHT:", "OK" if report["ok"] else "FAILED")
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
