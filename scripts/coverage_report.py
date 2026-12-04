"""薄入口：实际逻辑已收拢至框架核心模块 `scenario_evo.report`（通过 `campaign.py report` 调用）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.report import generate_reports  # noqa: E402


def main():
    generate_reports(verbose=True)


if __name__ == "__main__":
    main()
