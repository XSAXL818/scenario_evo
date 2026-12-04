"""固定策略批量场景生成与重放入口。"""
import sys
from scenario_evo.bootstrap import activate

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    activate()
    from scenario_evo.campaign import main
    raise SystemExit(main())
