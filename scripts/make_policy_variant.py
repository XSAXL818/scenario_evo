"""构造自车策略变体：改 policy.behavior 并重算内容指纹。

案例带 `content_hash`（除该字段外全部内容的规范哈希），直接改任何字段都会让指纹失效——
这是防篡改设计，不应绕过。本工具是唯一被认可的构造方式：改行为、重算指纹、校验通过后才写盘。

用法：
  python -X utf8 scripts/make_policy_variant.py \
      --case outputs/experiment_cases/cases/case_000003/scenario.json \
      --behavior aggressive --out-dir outputs/policy_variants/aggressive
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scenario_evo.interaction import interaction_hash          # noqa: E402
from scenario_evo.suite_domain import EGO_BEHAVIORS, validate_case  # noqa: E402
from scenario_evo.suite_runtime import policy_spec  # noqa: E402


def build_variant(case, behavior):
    """Return a validated copy of `case` with the given ego behaviour and a fresh fingerprint."""
    if behavior not in EGO_BEHAVIORS:
        raise ValueError(f"自车行为必须是 {sorted(EGO_BEHAVIORS)} 之一，收到 {behavior!r}")
    variant = json.loads(json.dumps(case))  # deep copy
    # The runtime asserts case["policy"] == policy_spec(behaviour) to refuse replaying with a
    # different policy implementation, so the block has to be rebuilt from that same source
    # rather than patched field by field.
    variant["policy"] = policy_spec(behavior)
    # The id must differ too, otherwise a variant and its origin are indistinguishable in reports.
    variant["id"] = f"{case.get('id', 'case')}__{behavior}"
    variant.pop("content_hash", None)
    variant["content_hash"] = interaction_hash(variant)
    validate_case(variant)
    return variant


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--behavior", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--name")
    args = parser.parse_args()

    source = ROOT / args.case if not Path(args.case).is_absolute() else Path(args.case)
    case = json.loads(source.read_text(encoding="utf-8"))
    before = case.get("content_hash")
    variant = build_variant(case, args.behavior)

    target = (ROOT / args.out_dir if not Path(args.out_dir).is_absolute() else Path(args.out_dir))
    target.mkdir(parents=True, exist_ok=True)
    destination = target / f"{args.name or source.parent.name}.json"
    destination.write_text(json.dumps(variant, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"behavior      : {variant['policy']['behavior']}")
    print(f"content_hash  : {before[:12] if before else '—'} -> {variant['content_hash'][:12]}")
    print(f"id            : {variant['id']}")
    print(f"validate      : OK")
    print(f"written       : {destination.relative_to(ROOT) if destination.is_relative_to(ROOT) else destination}")


if __name__ == "__main__":
    main()
