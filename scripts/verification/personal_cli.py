"""在本次新建的个人工作区验证文本编辑、失败和恢复，保留全部证据。"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from lab.personal import FILES, LAB, digest, verify_snapshot, workspace


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def cli(*args, failure=False):
    proc = subprocess.run(
        [ROOT / ".venv-lab/Scripts/python.exe", "-B", "-X", "utf8", "-m", "lab.personal", *args],
        cwd=ROOT, capture_output=True, encoding="utf8", errors="replace", timeout=150,
    )
    if failure:
        require(proc.returncode != 0 and "ZeroDivisionError" in proc.stderr, proc.stderr)
    else:
        require(proc.returncode == 0, proc.stderr)
    return proc.stdout.strip()


def hashes(folder):
    return {p.relative_to(folder): digest(p) for p in folder.rglob("*") if p.is_file()}


def run(book, count):
    versions = book / "snapshots"
    before = set(versions.iterdir())
    output = cli("run", book.name)
    version, = set(versions.iterdir()) - before
    result = verify_snapshot(version)
    require(version.name in output and result["outputs"]["spike_count"] == count, output)
    return version, result


def main():
    standard = [LAB / name for name in ("sim/lif.py", "apps/lif_app.py", "personal/notebook.py")]
    before = list(map(digest, standard))
    book = workspace(cli("new"))
    draft = book / "draft/notebook.py"
    original = draft.read_bytes()
    baseline, _ = run(book, 63)
    baseline_hashes = hashes(baseline)
    line = b"    applied_na = requested_na\n"
    require(original.count(line) == 1, "请核对模板中的变换位置")
    changed = original.replace(line, line[:-1] + b" * 0.8\n")
    draft.write_bytes(changed)
    saved, result = run(book, 33)
    require(result["inputs"]["requested_na"] == .5 and result["inputs"]["applied_na"] == .4,
            "输入电流与变换结果不符")
    require((saved / draft.name).read_bytes() == changed, "归档源码不符")
    published = hashes(book / "snapshots")
    draft.write_bytes(original.replace(line, line[:-1] + b" / 0\n"))
    cli("run", book.name, failure=True)
    require(hashes(book / "snapshots") == published and hashes(baseline) == baseline_hashes,
            "已发布版本有变化")
    source = hashes(book)
    require(saved.name in cli("list", book.name).split(), "缺失变更版")
    require(saved.name in cli("show", book.name, saved.name), "无法重开变更版")
    restored = workspace(cli("restore", book.name, saved.name))
    require(restored != book and all(digest(restored / "draft" / f) == digest(saved / f)
                                     for f in FILES), "恢复副本不符")
    replay, actual = run(restored, 33)
    require(actual == result and hashes(book) == source, "重跑结果或原工作区变化")
    require(list(map(digest, standard)) == before, "标准源码有变化")
    print(book.name, baseline.name, saved.name, "63 -> 33")
    print(restored.name, replay.name, "33")
    print("SHA256", dict(zip((p.name for p in standard), before)))


if __name__ == "__main__":
    main()
