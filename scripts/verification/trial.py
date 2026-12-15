"""标准工具专项验收，实际回读一次短窗 Run，并复核保存的科学数据。"""
import json
import sys

from verify import main, ROOT

if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    from lab.experiments.lif_run import verify_lif_run
    proof = main(["--standard"])
    [record] = (proof / "trial").glob("*/run.json")
    review = verify_lif_run(record.parent)
    (proof / "science.json").write_text(json.dumps(review.checks, indent=2), encoding="utf8")
    if not review.ok:
        raise ValueError(review.failed_checks)
    print("LIF", review.run_id, len(review.checks), "PASS")
