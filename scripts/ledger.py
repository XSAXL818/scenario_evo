"""实验台账：机器可读的追加式记录，供"实验 → 结论 → 下一轮"的自动迭代使用。

用法：
  python -X utf8 scripts/ledger.py --list
  python -X utf8 scripts/ledger.py --render
  python -X utf8 scripts/ledger.py --add --id L1.1 --hypothesis "..." \
      --design "..." --result "..." --verdict supports --artifact outputs/x

判定只允许 supports / refutes / inconclusive。任何论文主张必须能指到一条 supports。
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "docs" / "process_records" / "experiment_ledger.jsonl"
VERDICTS = ("supports", "refutes", "inconclusive", "pending")


def load():
    if not STORE.is_file():
        return []
    entries = []
    for line in STORE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            entries.append(json.loads(line))
    return entries


def append(entry):
    entries = load()
    if any(item["id"] == entry["id"] for item in entries):
        raise SystemExit(f"台账 ID 已存在：{entry['id']}（台账是追加式的，不改历史）")
    if entry["verdict"] not in VERDICTS:
        raise SystemExit(f"判定必须是 {VERDICTS}")
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with STORE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def render():
    entries = load()
    print("| ID | 假设 | 判定 | 结果 | 产物 |")
    print("| --- | --- | --- | --- | --- |")
    for item in entries:
        result = (item.get("result") or "").replace("|", "\\|").replace("\n", " ")
        print(f"| {item['id']} | {item.get('hypothesis','')} | **{item['verdict']}** | "
              f"{result[:160]} | {item.get('artifact','')} |")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--add", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--id")
    parser.add_argument("--hypothesis")
    parser.add_argument("--design")
    parser.add_argument("--result")
    parser.add_argument("--verdict", default="pending")
    parser.add_argument("--artifact", default="")
    parser.add_argument("--note", default="")
    args = parser.parse_args()
    if args.add:
        if not (args.id and args.hypothesis):
            raise SystemExit("--add 需要 --id 与 --hypothesis")
        append({"id": args.id, "hypothesis": args.hypothesis, "design": args.design or "",
                "result": args.result or "", "verdict": args.verdict,
                "artifact": args.artifact, "note": args.note})
        print(f"appended {args.id} ({args.verdict})")
    if args.render:
        render()
    if args.list:
        for item in load():
            print(f"{item['id']:8s} {item['verdict']:12s} {item.get('hypothesis','')[:70]}")
    if not (args.add or args.list or args.render):
        parser.print_help()


if __name__ == "__main__":
    main()
