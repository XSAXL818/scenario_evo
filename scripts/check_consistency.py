"""一致性终检：台账引用、关键数字、章节编号、残留旧表述。

只报告，不修改。修复由人按报告决定。
"""
import io
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKELETON = ROOT / "docs" / "process_records" / "PAPER_SKELETON.md"
LEDGER = ROOT / "docs" / "process_records" / "experiment_ledger.jsonl"

# Phrases that belong only inside a retraction context; anywhere else they are stale claims.
STALE = [
    ("完全分离", "该表述只应出现在撤回说明里"),
    ("超过全部语言模型", "已被 L15.3 否证（8.36 > 5.14）"),
    ("九条可移植的协议约束", "已降级为附录 A"),
    ("一个抗混淆的口径", "已改名为「一次失败的口径尝试」"),
    ("0/78", "碰撞率数字已改为 0/154 帧口径并附不可构造说明"),
]


def main():
    text = io.open(SKELETON, encoding="utf-8").read()
    lines = text.splitlines()
    ids = set()
    for line in io.open(LEDGER, encoding="utf-8"):
        if line.strip():
            ids.add(json.loads(line).get("id"))

    cited = sorted(set(re.findall(r"L\d+\.\d+", text)))
    missing = [cid for cid in cited if cid not in ids]
    print(f"[台账引用] 引用 {len(cited)} 条，缺失 {len(missing)}: {missing or '无'}")

    print("\n[章节编号]")
    headings = [line for line in lines if line.startswith("## ")]
    numbers = [re.match(r"## (\d+(?:\.\d+)*|附录 \w)", h) for h in headings]
    seen, duplicates = {}, []
    for heading, match in zip(headings, numbers):
        if not match:
            continue
        key = match.group(1)
        if key in seen:
            duplicates.append((key, seen[key], heading))
        seen[key] = heading
    for key, first, second in duplicates:
        print(f"  重复编号 {key}: 「{first}」 与 「{second}」")
    order = [m.group(1) for m in numbers if m]
    print(f"  编号顺序: {order}")
    if not duplicates:
        print("  无重复编号")

    print("\n[残留旧表述]")
    def section_of(line_no):
        for index in range(line_no - 1, -1, -1):
            if lines[index].startswith("## "):
                return lines[index].lstrip("# ").strip()
        return "?"

    for phrase, why in STALE:
        hits = [i + 1 for i, line in enumerate(lines) if phrase in line]
        for line_no in hits:
            section = section_of(line_no)
            retraction = (any(key in section for key in ("撤回", "零结果", "饱和", "普查"))
                      or any(key in lines[line_no - 1] for key in ("撤回", "留档", "已作废", "留档备查", "饱和表")))
            tag = "（在撤回/零结果章节内，允许）" if retraction else "（**不在撤回章节，需检查**）"
            print(f"  L{line_no} [{section}]: 「{phrase}」{tag}")

    print("\n[关键数字]")
    contrasts = {
        "cutin": ROOT / "outputs" / "cutin_per_metre_contrast.json",
        "defects": ROOT / "outputs" / "structural_metric_defects.json",
        "saturation": ROOT / "outputs" / "mainstream_metric_saturation.json",
    }
    cutin = json.loads(contrasts["cutin"].read_text(encoding="utf-8"))
    for label, value, expected in (
        ("rule 均值", round(cutin["rule"]["mean"], 3), 1.382),
        ("random 均值", round(cutin["random"]["mean"], 3), 1.042),
        ("p（非配对，已作废）", round(cutin["p_two_sided_exact"], 4), 0.0079),
    ):
        print(f"  {label}: 产物 {value} / 骨架引用 {expected} "
              f"{'一致' if value == expected else '不一致'}")
    defects = json.loads(contrasts["defects"].read_text(encoding="utf-8"))
    print(f"  静止帧 {defects['stationary_frames']}，其中 |a_lat|>0 的 {defects['stationary_frames_with_nonzero_a_lat']} 帧")
    print(f"  运动帧 {defects['moving_frames']}，min_box_ttc null {defects['min_box_ttc_null']}/{defects['runs']}")
    saturation = json.loads(contrasts["saturation"].read_text(encoding="utf-8"))
    print(f"  饱和表总运行 {saturation['total_runs']}，碰撞 {saturation['total_collisions']}")


if __name__ == "__main__":
    main()
