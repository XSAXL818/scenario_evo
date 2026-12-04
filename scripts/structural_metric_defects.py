"""Round-29: quantify the two structural defects that reviewers called the real contribution.

1) a_lat = v * omega is identically zero when the ego is stationary, so any scenario that blocks the
   ego earns a perfect lateral-comfort score.
2) min_box_ttc / lateral fields are missing-not-at-random across the recorded runs.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def iter_results():
    for result in ROOT.glob("outputs/**/cases/online_case/result.json"):
        try:
            yield result, json.loads(result.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue


def main():
    total = 0
    with_lateral = 0
    lateral_null = 0
    box_ttc_null = 0
    stationary_frames = 0
    moving_frames = 0
    lat_nonzero_while_stationary = 0

    for result, data in iter_results():
        total += 1
        phase = ((data.get("performance") or {}).get("online_phase") or {})
        lateral = phase.get("lateral") or {}
        if not lateral:
            lateral_null += 1
        else:
            with_lateral += 1
        if phase.get("min_box_ttc_s") is None:
            box_ttc_null += 1
        for row in data.get("trace") or []:
            block = row.get("performance") or {}
            speed = block.get("speed_mps")
            a_lat = block.get("lat_accel_mps2")
            if not isinstance(speed, (int, float)) or not isinstance(a_lat, (int, float)):
                continue
            if speed < 0.1:
                stationary_frames += 1
                if abs(a_lat) > 1e-9:
                    lat_nonzero_while_stationary += 1
            else:
                moving_frames += 1

    report = {
        "schema": "structural-metric-defects-v1",
        "runs_scanned": total,
        "lateral_block_missing": lateral_null,
        "lateral_block_present": with_lateral,
        "min_box_ttc_null": box_ttc_null,
        "frames_stationary": stationary_frames,
        "frames_moving": moving_frames,
        "lateral_nonzero_while_stationary": lat_nonzero_while_stationary,
        "note": ("a_lat = v*omega；v<0.1 m/s 时实测 a_lat 恒为 0，"
                 "因此把自车挡停的场景在横向舒适度上是满分。"),
    }
    print(f"运行数 {total}")
    print(f"lateral 块缺失 {lateral_null}/{total}，存在 {with_lateral}")
    print(f"min_box_ttc_s 为 null {box_ttc_null}/{total}")
    print(f"帧统计：静止 {stationary_frames}、运动 {moving_frames}")
    print(f"静止帧中 |a_lat|>0 的帧数：{lat_nonzero_while_stationary}"
          f"（期望 0，即该指标在自车停住时恒等于 0）")
    out = ROOT / "outputs" / "structural_metric_defects.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT:", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
