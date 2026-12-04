"""仅使用项目内新增依赖；其余基础库来自既有 chat_carla 环境。"""
import importlib.util
import sys
from .config import ROOT


def activate():
    for relative in ["vendor/python", "vendor/carla_python"]:
        path = ROOT / relative
        if path.is_dir():
            sys.path.insert(0, str(path))
    # conda 的 _editable_skbc_carla meta finder 会压过 sys.path；显式装载项目内 pyd。
    carla_module = sys.modules.get("carla")
    if carla_module is None:
        local_module = ROOT / "vendor/carla_1_0/carla.cp310-win_amd64.pyd"
        if not local_module.is_file():
            raise FileNotFoundError("项目内 CARLA Python 客户端不存在")
        spec = importlib.util.spec_from_file_location("carla", local_module)
        if spec is None or spec.loader is None:
            raise ImportError("无法装载项目内 CARLA Python 客户端")
        carla_module = importlib.util.module_from_spec(spec)
        sys.modules["carla"] = carla_module
        spec.loader.exec_module(carla_module)
