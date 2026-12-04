"""Export JSON cases and Python replay entry points (requires project runtime)."""
from pathlib import Path
from .pipeline import write_json


def export_case(case, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    write_json(folder / "scenario.json", case)
    # 以脚本所在位置找案例，工程移动后相对寻找 campaign.py，不写死本机根目录。
    (folder / "run.py").write_text('''"""生成的固定策略场景重放入口；依赖本工程运行时。"""
import pathlib, subprocess, sys
case = pathlib.Path(__file__).resolve().parent / "scenario.json"
root = next((p for p in case.parents if (p / "campaign.py").is_file()), None)
if root is None:
    raise SystemExit("请将案例放入本工程下，或使用 campaign.py replay --case 指定运行")
raise SystemExit(subprocess.call([sys.executable, str(root / "campaign.py"), "replay", "--case", str(case), *sys.argv[1:]]))
''', encoding="utf-8")
    status = {"python": "exported_requires_project_runtime", "json": "exported",
              "scenario_schema": case["schema"]}
    write_json(folder / "export_status.json", status)
    return status
