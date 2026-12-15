"""T11 隔离演练。只接受已经停止的 linked 验证样本。"""
from contextlib import closing
import json
from pathlib import Path
import re
import shutil
import sys
from uuid import uuid4

from continuity import stage
from verify import ROOT, require

sys.path.insert(0, str(ROOT))
from scripts import backup
from lab.experiments.lif_sweep import create_lif_sweep
from lab.personal import verify_snapshot
from review_science import review

BASE = ROOT / ".verify-neurolab"


def inventory(root):
    result = {}
    for path in root.rglob("*"):
        require(path.resolve() == path, "发现重定向路径")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = backup.sha256_file(path)
    return result


def evidence(db):
    with closing(backup.open_readonly(db)) as conn:
        require(not conn.execute("pragma foreign_key_check").fetchall(), "外键异常")
        rows = conn.execute("""
            select q.id, q.title, j.thought, j.next_step, e.kind, e.record_id
            from core_researchquestion q join core_journalentry j on j.question_id=q.id
            join core_experimentlink e on e.question_id=q.id
            join core_researchfocus f on f.question_id=q.id
            order by f.id desc
        """).fetchall()
        require(len(rows) == 1 and rows[0][4] == "run" and all(rows[0]), "缺少研究证据")
        return rows[0]


def drill(name, workspace, key):
    require(re.fullmatch(r"proof-[a-f0-9]{32}", name), "需要 linked 证据目录名")
    proof = BASE / name
    require(re.fullmatch(r"personal-[a-f0-9]{32}", workspace) and re.fullmatch(r"[a-f0-9]{32}", key), "个人编号异常")
    book = BASE / workspace
    version = book / "snapshots" / key
    for path in (proof, version):
        require(path.resolve(strict=True) == path, "样本路径异常")
    original = inventory(proof), inventory(version)
    prior = json.loads((proof / "report.json").read_bytes())
    require(prior["passed"] and prior["cleaned"], "需已结束的成功样本")
    result = verify_snapshot(version)
    require(result["inputs"]["applied_na"] == 0.4 and result["outputs"]["spike_count"] == 33,
            "个人版本不符合演练条件")
    work = BASE / ("bundle-" + uuid4().hex)
    work.mkdir()
    print(work, flush=True)
    source = work / "source"
    source.mkdir()
    db = source / "db.sqlite3"
    shutil.copy2(proof / "sample.sqlite3", db)
    notes = source / "notes"
    notes.mkdir()
    link = evidence(db)
    files = source / "files"
    shutil.copytree(proof / "trial", files / "trial")
    personal = Path("personal", book.name, "snapshots", version.name)
    shutil.copytree(version, files / personal)
    sweep = create_lif_sweep(currents=[0.38, 0.4, 0.5], sweeps_root=files / "sweeps")
    model = files / "model"
    model.mkdir()
    for item in ("sim/lif.py", "experiments/lif_run.py", "experiments/lif_sweep.py"):
        shutil.copy2(ROOT / "lab" / item, model)
    before = inventory(source)
    archive, _ = backup.create_backup(db, notes, work / "archive")
    shutil.copytree(files, archive / "files")
    hashes = inventory(files)
    require(hashes == inventory(archive / "files") and before == inventory(source), "备份时源发生变化")
    with (archive / "science.json").open("x", encoding="utf8") as out:
        json.dump(hashes, out, indent=2)
    backup.verify_snapshot(archive)
    sealed = inventory(archive)
    manifest = json.loads((archive / "science.json").read_bytes())
    require(manifest == inventory(archive / "files"), "科学清单异常")
    target = work / "restored"
    backup.restore_snapshot(archive, target)
    shutil.copytree(archive / "files", target / "files")
    restored = target / "files"
    require(inventory(restored) == manifest and evidence(target / "db.sqlite3") == link,
            "恢复内容不一致")
    require(verify_snapshot(restored / personal) == result, "个人输入输出变化")
    expected = {link[-1], sweep.sweep_id, version.name}
    checks = review(restored)
    require(len(checks) == 3 and {r["id"] for r in checks if r["ok"]} == expected, str(checks))
    broken = work / "incomplete"
    omitted = f"trial/{link[-1]}/trace.json"
    for rel in manifest:
        if rel != omitted:
            dest = broken / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(restored / rel, dest)
    partial = review(broken)
    require(len(partial) == 3 and [r["id"] for r in partial if not r["ok"]] == [link[-1]]
            and {r["id"] for r in partial if r["ok"]} == expected - {link[-1]}, str(partial))
    replay, report = stage(BASE, "replay", restored=target)
    require(report["instance"]["pid"] != prior["instance"]["pid"] and
            all(method == "GET" for method, _ in report["requests"]), "重开未隔离")
    require(original == (inventory(proof), inventory(version)) and sealed == inventory(archive)
            and before == inventory(source), "原件变化")
    with (work / "report.json").open("x", encoding="utf8") as out:
        json.dump(dict(source=name, evidence=link, checks=checks, omitted=omitted,
                       partial=partial, replay=replay.name, archive=sealed, passed=True),
                  out, ensure_ascii=False, indent=2)
    print("PASS", replay.name, len(report["steps"]), "PNG")


if __name__ == "__main__":
    drill(*sys.argv[1:])

