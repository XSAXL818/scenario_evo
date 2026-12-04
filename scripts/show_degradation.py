"""Group relative-degradation records by matrix and condition."""
import collections
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "outputs" / "relative_degradation.json"


def main():
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_INPUT
    data = json.loads(source.read_text(encoding="utf-8"))
    groups = collections.defaultdict(list)
    for record in data["records"]:
        groups[(record["matrix"], record["condition"])].append(record)
    header = f"{'matrix':26s} {'cond':16s} {'n':>2s} {'d_rss':>8s} {'d_jerk':>8s} {'d_prog':>8s}"
    print(header)
    for (matrix, condition), rows in sorted(groups.items()):
        def mean(key):
            values = [r["degradation"].get(key) for r in rows
                      if r["degradation"].get(key) is not None]
            return statistics.fmean(values) if values else None

        def fmt(value):
            return "—" if value is None else f"{value:+.2f}"

        print(f"{matrix:26s} {condition:16s} {len(rows):2d} "
              f"{fmt(mean('min_rss_margin_m')):>8s} "
              f"{fmt(mean('jerk_exposure_s')):>8s} "
              f"{fmt(mean('ego_progress_m')):>8s}")


if __name__ == "__main__":
    main()
