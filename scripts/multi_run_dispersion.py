"""量化同一配置多次运行（原始 + 回放）在指定时刻的离散度。

用法：
  python -X utf8 scripts/multi_run_dispersion.py --dir outputs/periodic_v3_norec_rule
  python -X utf8 scripts/multi_run_dispersion.py --dir ... --times 9,10,11,12

读取 <dir>/cases/online_case/result.json 与 <dir>/repeats/partial_*.json、replay_*.json。
只读分析，不连接 CARLA，不调用模型。
"""
import argparse
import glob
import json
from pathlib import Path


def load_runs(base):
    runs = {}
    original = Path(base) / "cases" / "online_case" / "result.json"
    if original.is_file():
        runs["original"] = json.loads(original.read_text(encoding="utf-8"))
    for pattern, label in (("repeats/partial_*.json", "partial"), ("repeats/replay_*.json", "replay"),
                           ("repeats_matched/partial_*.json", "matched_partial"),
                           ("repeats_matched/replay_*.json", "matched_replay")):
        for path in sorted(glob.glob(str(Path(base) / pattern))):
            name = Path(path).stem
            runs[label + ":" + name.split("_")[-1]] = json.loads(Path(path).read_text(encoding="utf-8"))
    return runs


def at(result, time_s):
    for row in result["trace"]:
        if abs(row["time_s"] - time_s) < 1e-6:
            return row
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True)
    parser.add_argument("--times", default="9,10,11,11.5,12,13,14,15,16")
    args = parser.parse_args()
    runs = load_runs(args.dir)
    if not runs:
        print("没有找到可比较的运行")
        return
    print("参与比较的运行:", ", ".join(runs))
    times = [float(value) for value in args.times.split(",")]
    print()
    print("%6s %10s %10s %10s %10s %10s" % ("t", "runs", "speed_min", "speed_max", "speed_spread", "x_spread"))
    for time_s in times:
        speeds, xs = [], []
        for result in runs.values():
            row = at(result, time_s)
            if row is None:
                continue
            speeds.append(row["ego_speed_mps"])
            xs.append(row["ego_x"])
        if len(speeds) < 2:
            print("%6.2f %10d   (不足两段轨迹)" % (time_s, len(speeds)))
            continue
        print("%6.2f %10d %10.4f %10.4f %10.4f %10.4f" % (
            time_s, len(speeds), min(speeds), max(speeds), max(speeds) - min(speeds), max(xs) - min(xs)))


if __name__ == "__main__":
    main()
