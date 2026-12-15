"""研究版本的本机冷备份。仅复制，绝不覆盖源或恢复目标。"""
from contextlib import closing
import json
from pathlib import Path
import shutil
from uuid import uuid4

import backup

ROOT = backup.REPO_ROOT
BASE = ROOT / ".verify-neurolab"


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def files(root):
    require(root.resolve() == root, "不允许目录重定向")
    if root.is_file():
        yield root
    elif root.is_dir():
        for item in root.iterdir():
            yield from files(item)


def inventory():
    roots = [ROOT / "data", BASE / "standard", BASE / "studio", *BASE.glob("personal-*")]
    return {p.relative_to(ROOT).as_posix(): backup.sha256_file(p)
            for root in roots for p in files(root)}


def rows(path):
    with closing(backup.open_readonly(path)) as db:
        require(db.execute("pragma integrity_check").fetchall() == [("ok",)], "数据库损坏")
        require(not db.execute("pragma foreign_key_check").fetchall(), "外键异常")
        tables = db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")
        return {name: set(db.execute('select * from "' + name.replace('"', '""') + '"'))
                for name, in tables.fetchall()}


def compare(old, new):
    before, after = rows(old), rows(new)
    for table, records in before.items():
        require(table in after and records <= after[table], "已有数据变化 " + table)
        if table not in {"auth_permission", "django_content_type", "django_migrations"}:
            require(records == after[table], "出现额外数据 " + table)
    return {name: len(values) for name, values in after.items()}


def create():
    base = ROOT / "backups" / ("research-" + uuid4().hex)
    require(base.resolve() == base, "备份路径重定向")
    base.mkdir()
    print(base, flush=True)
    db = backup.DEFAULT_DB
    require(db.resolve() == db and db.is_file(), "正式库路径异常")
    prior = backup.sha256_file(db)
    manifest = inventory()
    archive, info = backup.create_backup(backups_root=base)
    require(rows(db) == rows(archive / "db.sqlite3"), "库快照不一致")
    for rel, digest in manifest.items():
        target = base / "files" / rel
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as out, (ROOT / rel).open("rb") as src:
            shutil.copyfileobj(src, out)
        require(backup.sha256_file(target) == digest, "科学文件复制失败")
    require(prior == backup.sha256_file(db) and manifest == inventory(), "备份期间数据变化")
    require(info["notes"]["files"] == backup.collect_notes(backup.DEFAULT_NOTES)[0], "笔记变化")
    with (base / "research.json").open("x", encoding="utf8") as out:
        json.dump(dict(database=prior, archive=archive.name, files=manifest), out, indent=2)
    print("PASS", len(manifest), "files", info["notes"]["count"], "notes")
    return base


def restore(base, name):
    require(base.parent == ROOT / "backups" and base.name.startswith("research-")
            and base.resolve() == base and name.isalnum(), "恢复路径异常")
    info = json.loads((base / "research.json").read_bytes())
    archive = base / info["archive"]
    require(archive.parent == base and archive.resolve() == archive, "快照路径异常")
    target = base / name
    require(not target.exists() and target.resolve() == target, "仅允许新目录")
    backup.verify_snapshot(archive)
    backup.restore_snapshot(archive, target)
    for rel, digest in info["files"].items():
        src = base / "files" / rel
        dest = target / "files" / rel
        require(src.resolve().is_relative_to(base / "files") and src.resolve() == src
                and dest.resolve().is_relative_to(target / "files"), "文件路径异常")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with src.open("rb") as stream, dest.open("xb") as out:
            shutil.copyfileobj(stream, out)
        require(backup.sha256_file(dest) == digest, "恢复文件校验失败")
    return target


if __name__ == "__main__":
    create()
