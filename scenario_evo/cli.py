import argparse
import importlib.metadata
import importlib.util
import json
import os
from datetime import datetime
from pathlib import Path
from .config import ROOT, load_env


def doctor(check_carla=False):
    import sys
    info = {"python": sys.executable, "packages": {},
            "llm": {"key_configured": bool(os.environ.get("LLM_API_KEY")),
                    "model_configured": bool(os.environ.get("LLM_MODEL"))},
            "laya_model_path_configured": bool(os.environ.get("LAYA_MODEL_PATH")),
            "hf_home": os.environ.get("HF_HOME")}
    for name in ["carla", "laya", "openai"]:
        spec = importlib.util.find_spec(name)
        info["packages"][name] = {"installed": spec is not None, "path": spec.origin if spec else None}
        try:
            info["packages"][name]["version"] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass
    if check_carla:
        try:
            from .carla_backend import connect
            client = connect()
            info["carla_server"] = {"connected": True, "version": client.get_server_version(),
                                    "map": client.get_world().get_map().name}
        except Exception as exc:
            info["carla_server"] = {"connected": False, "error_type": type(exc).__name__}
    print(json.dumps(info, ensure_ascii=False, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser(description="LLM 多智能体失效机制反馈演示")
    parser.add_argument("--mode", choices=["mock", "llm"], default="mock")
    parser.add_argument("--backend", choices=["toy", "carla"], default="toy")
    parser.add_argument("--scheduler", choices=["default", "laya"], default="default")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--doctor", action="store_true")
    parser.add_argument("--check-carla", action="store_true")
    args = parser.parse_args(argv)
    load_env(args.env_file)
    if args.doctor:
        doctor(args.check_carla)
        return 0
    if not 1 <= args.rounds <= 10:
        parser.error("最小示例限制 --rounds 在 1..10，避免意外批量调用")
    out = args.out or ROOT / "outputs" / datetime.now().strftime("run_%Y%m%d_%H%M%S_%f")
    from .agents import AgentTeam, LayaScheduler
    from .pipeline import run_pipeline
    try:
        from .llm import ChatClient
        client = ChatClient() if args.mode == "llm" else None
        laya = None
        if args.scheduler == "laya":
            from .config import required
            # 不隐式下载任何权重。
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            laya = LayaScheduler(required("LAYA_MODEL_PATH"), os.environ.get("LAYA_DEVICE", "cpu"))
        if args.backend == "carla":
            from .carla_backend import CarlaSimulator
            simulator = CarlaSimulator()
        else:
            from .simulator import ToySimulator
            simulator = ToySimulator()
        run_pipeline(AgentTeam(client), simulator, out, args.rounds, laya, args.mode)
        print(f"输出目录：{out.resolve()}")
        return 0
    except Exception as exc:
        message = str(exc).replace(os.environ.get("LLM_API_KEY") or "\x00", "[REDACTED]")
        print(f"运行失败（不回退为 mock）：{type(exc).__name__}: {message}")
        return 1
