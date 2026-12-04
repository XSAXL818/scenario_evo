"""比较两个 result.json 的轨迹是否逐帧一致，量化平台可复现性。

用法：
  python -X utf8 scripts/compare_traces.py A.json B.json [--times 6,8,9,10]

只读分析；不连接 CARLA，不调用模型。
"""
import argparse
import json
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def row_at(result, time_s, tolerance=1e-6):
    for row in result["trace"]:
        if abs(row["time_s"] - time_s) < tolerance:
            return row
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--times", default="6,8,9,10")
    args = parser.parse_args()
    first, second = load(args.a), load(args.b)
    left, right = first["trace"], second["trace"]
    print("frames", len(left), len(right))

    first_divergence = None
    for index, (row_a, row_b) in enumerate(zip(left, right)):
        delta_x = row_b["ego_x"] - row_a["ego_x"]
        delta_v = row_b["ego_speed_mps"] - row_a["ego_speed_mps"]
        if abs(delta_x) > 0 or abs(delta_v) > 0:
            first_divergence = (index, row_a["time_s"], delta_x, delta_v)
            break
    if first_divergence is None:
        print("轨迹逐帧一致（ego_x 与 ego_speed 完全相同）")
    else:
        index, time_s, delta_x, delta_v = first_divergence
        print("首个分叉帧", index, "t=", time_s, "dx=", delta_x, "dv=", delta_v)

    for time_s in [float(value) for value in args.times.split(",")]:
        row_a, row_b = row_at(first, time_s), row_at(second, time_s)
        if row_a is None or row_b is None:
            continue
        print("t=%.2f x %.6f/%.6f dx=%+.6f v %.6f/%.6f dv=%+.6f" % (
            time_s, row_a["ego_x"], row_b["ego_x"], row_b["ego_x"] - row_a["ego_x"],
            row_a["ego_speed_mps"], row_b["ego_speed_mps"],
            row_b["ego_speed_mps"] - row_a["ego_speed_mps"]))

    reference = (first["periodic"]["reference_state"]["time_s"],
                 second["periodic"]["reference_state"]["time_s"])
    print("reference_state time_s", reference)


if __name__ == "__main__":
    main()
