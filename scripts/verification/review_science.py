"""用实验环境只读核验隔离目录。缺失的整条记录由备份清单对照发现。"""

import argparse
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(PROJECT))

from lab.experiments.lif_run import verify_lif_run
from lab.experiments.lif_sweep import verify_lif_sweep
from lab.personal import verify_snapshot


def _check(kind, path):
    if path.resolve() != path or not path.is_dir():
        raise ValueError("原件目录不存在或路径被重定向")
    if any(item.resolve() != item for item in path.iterdir()):
        raise ValueError("原件包含重定向文件")
    if kind == "personal":
        # 只校验清单、文件摘要和结果结构，不导入副本源码。
        verify_snapshot(path)
        return
    report = verify_lif_run(path) if kind == "run" else verify_lif_sweep(path)
    if not report.ok:
        raise ValueError("核验失败：" + "、".join(report.failed_checks))


def review(root: Path) -> list[dict]:
    root = root.absolute()
    if not root.is_relative_to(PROJECT) or root.resolve() != root or not root.is_dir():
        raise ValueError("需要项目内未重定向的隔离目录")
    rows = []
    for kind, pattern in (("run", "trial/*"), ("sweep", "sweeps/*"),
                          ("personal", "personal/*/snapshots/*")):
        for path in sorted(root.glob(pattern)):
            error = ""
            try:
                _check(kind, path)
            except Exception as exc:
                # 单条损坏不能阻断后续原件的独立核验。
                error = f"{type(exc).__name__}：{exc}"
            rows.append({"kind": kind, "id": path.name, "ok": not error, "error": error})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    results = review(parser.parse_args().root)
    print(json.dumps(results, indent=2))
    sys.exit(0 if results and all(row["ok"] for row in results) else 1)
