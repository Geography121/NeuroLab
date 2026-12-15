"""隔离标准工具的临时快照。保留既有 Run 三件套，保存时不重新计算。"""
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4

import numpy as np

from lab.experiments.lif_run import create_lif_run
from lab.sim.lif import LIFParams, LIFResult


RUN_ID = re.compile(r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}")
FILES = ("run.json", "trace.json", "membrane_potential.png")


def safe(path):
    if path.resolve() != path.absolute():
        raise ValueError("拒绝重定向目录或文件")
    return path


def digest(path):
    return sha256(safe(path).read_bytes()).hexdigest()


def fingerprint(path):
    return {name: digest(path / name) for name in FILES}


class Snapshots:
    def __init__(self, output):
        self.output = Path(output).absolute()
        self.root = self.output.parent / "snapshots"
        boundary = Path(__file__).resolve().parents[2] / ".verify-neurolab"
        if not self.output.parent.is_relative_to(boundary) or self.output == self.root:
            raise ValueError("只允许写入隔离实验目录")
        safe(self.root)
        safe(self.output)

    def create(self, snapshot, context):
        record = create_lif_run(
            params=snapshot["params"], current_na=snapshot["current_na"],
            duration_ms=snapshot["duration_ms"], runs_root=safe(self.root),
        )
        # 清单以外的三件套即原始 Run。仅保存归属摘要，不将入口凭据写入文件。
        meta = dict(context=sha256(context.encode()).hexdigest(), hashes=fingerprint(record.run_dir),
                    current=snapshot["current_na"], duration=snapshot["duration_ms"])
        with safe(self.root / (record.run_id + ".json")).open("x", encoding="utf8") as stream:
            json.dump(meta, stream)
        return record.run_id

    def info(self, key, context):
        if not RUN_ID.fullmatch(key):
            raise ValueError("无效快照编号")
        meta = json.loads(safe(self.root / (key + ".json")).read_text(encoding="utf8"))
        if not isinstance(meta, dict) or meta.get("context") != sha256(context.encode()).hexdigest():
            raise ValueError("快照与本次入口不符")
        return meta

    def history(self, context):
        rows = []
        for path in sorted(safe(self.root).glob("*.json"), reverse=True):
            try:
                meta = self.info(path.stem, context)
                rows.append((path.stem, float(meta["current"]), float(meta["duration"])))
            except (ValueError, OSError, KeyError, TypeError):
                continue
        return rows

    def read(self, key, context):
        meta = self.info(key, context)
        src = self.root / key
        if fingerprint(src) != meta["hashes"]:
            raise ValueError("原件校验失败")
        doc = json.loads((src / "run.json").read_text(encoding="utf8"))
        trace = json.loads((src / "trace.json").read_text(encoding="utf8"))
        if doc["run_id"] != key or trace["run_id"] != key:
            raise ValueError("快照编号不匹配")
        params = LIFParams(**doc["model"]["parameters"])
        sim = doc["simulation"]
        analysis = doc["analysis"]
        result = LIFResult(params=params, dt_ms=sim["dt_ms"], t_ms=np.array(trace["t_ms"]),
                           v_mv=np.array(trace["v_mv"]), spike_times_ms=np.array(analysis["spike_times_ms"]))
        return dict(params=params, result=result, current_na=sim["input"]["current_na"],
                    duration_ms=sim["duration_ms"], analytic_rate_hz=analysis["analytic_rate_hz"],
                    revision=doc["model"]["science_revision"], source=doc["model"]["source_sha256"])

    def published(self, key, context):
        meta = self.info(key, context)
        dest = safe(self.output / key)
        if not dest.exists():
            return False
        if fingerprint(dest) != meta["hashes"]:
            raise ValueError("已存在的记录不一致，拒绝覆盖")
        return True

    def publish(self, key, context):
        if self.published(key, context):
            return key
        meta = self.info(key, context)
        safe(self.output).mkdir(parents=True, exist_ok=True)
        stage = safe(self.root) / ("pending-" + uuid4().hex)
        stage.mkdir()
        for name in FILES:
            with (stage / name).open("xb") as stream:
                stream.write(safe(self.root / key / name).read_bytes())
        if fingerprint(stage) != meta["hashes"]:
            raise ValueError("暂存校验失败")
        # 同一卷上整目录发布。失败暂存保留供排查，不清理快照或改写旧结果。
        try:
            stage.rename(safe(self.output / key))
        except OSError:
            if not self.published(key, context):
                raise
        return key
