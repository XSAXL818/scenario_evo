"""无需安装工程包，直接 python run.py ...。"""
from scenario_evo.cli import main

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
