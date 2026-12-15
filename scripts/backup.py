"""NeuroLab A4：数据库与笔记的一致性备份、复核与恢复演练（仅标准库）。

在仓库根目录 d:\\NeuroLab 执行：

    .\\.venv\\Scripts\\python.exe scripts\\backup.py create
    .\\.venv\\Scripts\\python.exe scripts\\backup.py verify backups\\<快照目录>
    .\\.venv\\Scripts\\python.exe scripts\\backup.py restore backups\\<快照目录> --target backups\\restore-drill-<时间>
    .\\.venv\\Scripts\\python.exe scripts\\backup.py drill

设计约束（见 docs/DECISIONS.md D26–D29）：
- 数据库用 ``VACUUM INTO`` 生成一致快照，服务器运行中执行也安全；
- 快照包含 ``db.sqlite3``、``notes\\``、``manifest.json``、``checksums.sha256``；
- ``restore`` 只写不存在或为空的目标目录，绝不覆盖现有数据；
- 本脚本从不修改真实数据库与真实笔记，失败时也不删除任何旧快照。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO_ROOT / "web" / "db.sqlite3"
DEFAULT_NOTES = REPO_ROOT / "vault" / "notes"
DEFAULT_BACKUPS = REPO_ROOT / "backups"
MANAGE_PY = REPO_ROOT / "web" / "manage.py"
FORMAT_VERSION = 1
SKIP_DIRS = {".obsidian", ".trash", ".git", ".stversions"}
COUNTED_TABLES = ("core_topic", "core_resource", "core_noteindex", "auth_user")
SERVER_START_TIMEOUT = 30.0


class BackupError(RuntimeError):
    """备份、复核或恢复失败；消息直接展示给用户。"""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def open_readonly(db_path: Path) -> sqlite3.Connection:
    """以只读方式连接数据库，避免任何误写。"""
    quoted = urllib.parse.quote(db_path.resolve().as_posix(), safe="/:")
    return sqlite3.connect(f"file:{quoted}?mode=ro", uri=True)


def database_report(db_path: Path) -> dict[str, Any]:
    """返回完整性检查结果与关键表行数（只读）。"""
    if not db_path.is_file():
        raise BackupError(f"数据库文件不存在：{db_path}")
    conn = open_readonly(db_path)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        row_counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in COUNTED_TABLES
            if table in tables
        }
    finally:
        conn.close()
    return {
        "integrity_check": integrity,
        "row_counts": row_counts,
        "sqlite_version": sqlite3.sqlite_version,
    }


def create_snapshot(db_path: Path, dest: Path) -> None:
    """用 VACUUM INTO 从只读连接生成一致快照；目标文件不得已存在。"""
    if dest.exists():
        raise BackupError(f"快照目标已存在，拒绝覆盖：{dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    conn = open_readonly(db_path)
    try:
        conn.execute("VACUUM INTO ?", (str(dest),))
    except sqlite3.Error as exc:
        raise BackupError(f"数据库快照失败：{exc}") from exc
    finally:
        conn.close()

def collect_notes(notes_root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """列出笔记目录下的普通文件与哈希；跳过隐藏目录、内部目录和符号链接。"""
    files: list[dict[str, Any]] = []
    skipped: list[str] = []
    if not notes_root.is_dir():
        skipped.append(f"笔记目录不存在：{notes_root}")
        return files, skipped
    for dirpath, dirnames, filenames in os.walk(notes_root, followlinks=False):
        current = Path(dirpath)
        kept: list[str] = []
        for name in sorted(dirnames):
            child = current / name
            label = _relative(child, notes_root)
            if name.startswith(".") or name in SKIP_DIRS:
                skipped.append(f"目录：{label}")
            elif child.is_symlink():
                skipped.append(f"符号链接目录：{label}")
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            child = current / name
            label = _relative(child, notes_root)
            if name.startswith("."):
                skipped.append(f"隐藏文件：{label}")
                continue
            if child.is_symlink():
                skipped.append(f"符号链接文件：{label}")
                continue
            if not child.is_file():
                continue
            files.append(
                {
                    "path": label,
                    "bytes": child.stat().st_size,
                    "sha256": sha256_file(child),
                }
            )
    files.sort(key=lambda item: item["path"])
    return files, skipped


def _next_snapshot_dir(backups_root: Path) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    candidate = backups_root / stamp
    suffix = 1
    while candidate.exists():
        suffix += 1
        candidate = backups_root / f"{stamp}-{suffix}"
    return candidate


def _expected_entries(manifest: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    database = manifest["database"]
    entries = [
        (
            "db.sqlite3",
            {"bytes": database["bytes"], "sha256": database["sha256"]},
        )
    ]
    for item in manifest["notes"]["files"]:
        entries.append(
            (
                f"notes/{item['path']}",
                {"bytes": item["bytes"], "sha256": item["sha256"]},
            )
        )
    return entries


def _write_manifest(
    snapshot_dir: Path,
    manifest: dict[str, Any],
    entries: list[tuple[str, dict[str, Any]]],
) -> None:
    (snapshot_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [f"{info['sha256']}  {name}" for name, info in entries]
    (snapshot_dir / "checksums.sha256").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def _extra_note_files(snapshot_dir: Path, manifest: dict[str, Any]) -> list[str]:
    """找出清单之外的多余笔记文件，仅提示，不判定失败。"""
    notes_dir = snapshot_dir / "notes"
    if not notes_dir.is_dir():
        return []
    listed = {item["path"] for item in manifest["notes"]["files"]}
    extras: list[str] = []
    for dirpath, dirnames, filenames in os.walk(notes_dir, followlinks=False):
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        for name in filenames:
            if name.startswith("."):
                continue
            relative = _relative(Path(dirpath) / name, notes_dir)
            if relative not in listed:
                extras.append(relative)
    return sorted(extras)
def create_backup(
    db_path: Path = DEFAULT_DB,
    notes_root: Path = DEFAULT_NOTES,
    backups_root: Path = DEFAULT_BACKUPS,
) -> tuple[Path, dict[str, Any]]:
    """创建完整备份，返回（快照目录，清单）；失败时不留可误用的半成品。"""
    if not db_path.is_file():
        raise BackupError(f"数据库文件不存在：{db_path}")
    backups_root.mkdir(parents=True, exist_ok=True)
    final_dir = _next_snapshot_dir(backups_root)
    work_dir = backups_root / f".tmp-{final_dir.name}-{os.getpid()}"
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir()

    try:
        source_report = database_report(db_path)
        snapshot_file = work_dir / "db.sqlite3"
        create_snapshot(db_path, snapshot_file)
        snapshot_report = database_report(snapshot_file)
        if snapshot_report["integrity_check"] != "ok":
            raise BackupError(f"快照完整性检查失败：{snapshot_report['integrity_check']}")
        if snapshot_report["row_counts"] != source_report["row_counts"]:
            raise BackupError(
                "快照行数与源库不一致："
                f"{snapshot_report['row_counts']} != {source_report['row_counts']}"
            )

        files, skipped = collect_notes(notes_root)
        notes_dir = work_dir / "notes"
        notes_dir.mkdir()
        for item in files:
            source = notes_root / item["path"]
            target = notes_dir / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if sha256_file(target) != item["sha256"]:
                raise BackupError(f"复制后哈希不一致：notes/{item['path']}")

        database_info = {
            "bytes": snapshot_file.stat().st_size,
            "sha256": sha256_file(snapshot_file),
        }
        entries: list[tuple[str, dict[str, Any]]] = [("db.sqlite3", database_info)]
        entries.extend(
            (
                f"notes/{item['path']}",
                {"bytes": item["bytes"], "sha256": item["sha256"]},
            )
            for item in files
        )
        manifest: dict[str, Any] = {
            "format": FORMAT_VERSION,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "database": {
                "file": "db.sqlite3",
                **database_info,
                **snapshot_report,
            },
            "notes": {
                "root": "notes",
                "count": len(files),
                "bytes": sum(item["bytes"] for item in files),
                "files": files,
            },
            "skipped": skipped,
            "checksums": "checksums.sha256",
            "tool": "scripts/backup.py",
        }
        _write_manifest(work_dir, manifest, entries)
        verify_snapshot(work_dir)
        work_dir.rename(final_dir)
    except Exception as exc:
        failed_dir = backups_root / f".failed-{final_dir.name}-{os.getpid()}"
        try:
            if work_dir.exists():
                work_dir.rename(failed_dir)
        except OSError:
            pass
        if isinstance(exc, BackupError):
            raise BackupError(f"{exc}（未完成的现场保留在 {failed_dir}）") from exc
        raise BackupError(f"备份失败：{exc}（现场保留在 {failed_dir}）") from exc

    return final_dir, manifest


def verify_snapshot(snapshot_dir: Path) -> dict[str, Any]:
    """按清单逐文件复核：缺失、大小或 SHA256 不符都判定失败。"""
    manifest_path = snapshot_dir / "manifest.json"
    if not manifest_path.is_file():
        raise BackupError(f"缺少 manifest.json：{snapshot_dir}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BackupError(f"manifest.json 无法解析：{exc}") from exc
    if manifest.get("format") != FORMAT_VERSION:
        raise BackupError(f"不支持的清单格式：{manifest.get('format')}")

    problems: list[str] = []
    checked = 0
    for relative, info in _expected_entries(manifest):
        path = snapshot_dir / relative
        if not path.is_file():
            problems.append(f"缺少文件：{relative}")
            continue
        size = path.stat().st_size
        if size != info["bytes"]:
            problems.append(f"大小不符：{relative}（{size} != {info['bytes']}）")
        if sha256_file(path) != info["sha256"]:
            problems.append(f"哈希不符：{relative}")
        checked += 1

    row_counts: dict[str, int] = {}
    database_file = snapshot_dir / "db.sqlite3"
    if database_file.is_file():
        report = database_report(database_file)
        row_counts = report["row_counts"]
        if report["integrity_check"] != "ok":
            problems.append(f"数据库完整性检查失败：{report['integrity_check']}")
        expected_rows = manifest["database"].get("row_counts", {})
        if row_counts != expected_rows:
            problems.append(f"数据库行数不符：{row_counts} != {expected_rows}")

    checksums_file = snapshot_dir / "checksums.sha256"
    if checksums_file.is_file():
        expected_lines = {
            f"{info['sha256']}  {name}" for name, info in _expected_entries(manifest)
        }
        actual_lines = {
            line.strip()
            for line in checksums_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        if actual_lines != expected_lines:
            problems.append("checksums.sha256 与 manifest.json 不一致")

    if problems:
        raise BackupError("快照校验失败：\n  - " + "\n  - ".join(problems))
    return {
        "checked": checked,
        "row_counts": row_counts,
        "notes": manifest["notes"]["count"],
        "extras": _extra_note_files(snapshot_dir, manifest),
    }


def restore_snapshot(snapshot_dir: Path, target_dir: Path) -> dict[str, Any]:
    """把快照恢复到不存在或为空的目标目录；任何已有内容都拒绝覆盖。"""
    snapshot_dir = snapshot_dir.resolve()
    target_dir = target_dir.resolve()
    if not snapshot_dir.is_dir():
        raise BackupError(f"快照目录不存在：{snapshot_dir}")
    if target_dir.exists():
        if not target_dir.is_dir():
            raise BackupError(f"目标路径已存在且不是目录：{target_dir}")
        if any(target_dir.iterdir()):
            raise BackupError(f"目标目录不是空的，拒绝覆盖：{target_dir}")

    verify_snapshot(snapshot_dir)

    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(snapshot_dir / "db.sqlite3", target_dir / "db.sqlite3")
    notes_source = snapshot_dir / "notes"
    if notes_source.is_dir():
        shutil.copytree(notes_source, target_dir / "notes")
    else:
        (target_dir / "notes").mkdir()
    shutil.copy2(snapshot_dir / "manifest.json", target_dir / "manifest.json")
    checksums = snapshot_dir / "checksums.sha256"
    if checksums.is_file():
        shutil.copy2(checksums, target_dir / "checksums.sha256")

    report = verify_snapshot(target_dir)
    return {
        "target": target_dir,
        "checked": report["checked"],
        "row_counts": report["row_counts"],
        "notes": report["notes"],
    }


def _format_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "（无数据表）"
    return "，".join(f"{name}={value}" for name, value in counts.items())


def _http_get(url: str, timeout: float = 10.0) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        raise BackupError(f"无法访问 {url}：{exc.reason}") from exc


def _read_site_data(db_path: Path) -> dict[str, Any]:
    """直接用只读 SQL 读出应恢复出来的内容，作为 Django 查询的比对基准。"""
    conn = open_readonly(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        topics = (
            [[row[0], row[1]] for row in conn.execute(
                "SELECT slug, name FROM core_topic ORDER BY slug"
            )]
            if "core_topic" in tables
            else []
        )
        resources = (
            [row[0] for row in conn.execute("SELECT title FROM core_resource ORDER BY id")]
            if "core_resource" in tables
            else []
        )
        notes = (
            [[row[0], row[1]] for row in conn.execute(
                "SELECT relative_path, title FROM core_noteindex ORDER BY relative_path"
            )]
            if "core_noteindex" in tables
            else []
        )
        note_topics: dict[str, list[str]] = {
            path: [] for path, _title in notes
        }
        if {"core_noteindex", "core_noteindex_topics", "core_topic"} <= tables:
            query = (
                "SELECT ni.relative_path, t.slug "
                "FROM core_noteindex_topics link "
                "JOIN core_noteindex ni ON ni.id = link.noteindex_id "
                "JOIN core_topic t ON t.id = link.topic_id "
                "ORDER BY ni.relative_path, t.slug"
            )
            for path, slug in conn.execute(query):
                note_topics.setdefault(path, []).append(slug)
        users = (
            conn.execute("SELECT COUNT(*) FROM auth_user").fetchone()[0]
            if "auth_user" in tables
            else 0
        )
    finally:
        conn.close()
    return {
        "topics": topics,
        "resources": resources,
        "notes": notes,
        "note_topics": note_topics,
        "users": users,
    }


def _live_fingerprint(db_path: Path, notes_root: Path) -> dict[str, Any]:
    """记录真实数据库与笔记的哈希，用于证明演练没有改动真实数据。"""
    fingerprint: dict[str, Any] = {
        "database_sha256": sha256_file(db_path) if db_path.is_file() else None,
        "notes": {},
    }
    if notes_root.is_dir():
        for dirpath, dirnames, filenames in os.walk(notes_root, followlinks=False):
            dirnames[:] = sorted(
                name for name in dirnames if not name.startswith(".")
            )
            for name in sorted(filenames):
                if name.startswith("."):
                    continue
                path = Path(dirpath) / name
                if path.is_symlink() or not path.is_file():
                    continue
                fingerprint["notes"][_relative(path, notes_root)] = sha256_file(path)
    return fingerprint


def _restored_env(drill_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["NEUROLAB_DB"] = str((drill_dir / "db.sqlite3").resolve())
    env["NEUROLAB_NOTES_ROOT"] = str((drill_dir / "notes").resolve())
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run_manage(env: dict[str, str], *arguments: str) -> str:
    result = subprocess.run(
        [sys.executable, str(MANAGE_PY), *arguments],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise BackupError(
            f"manage.py {' '.join(arguments)} 失败：\n{result.stdout}\n{result.stderr}"
        )
    return result.stdout


_DJANGO_QUERY = """
import json
from django.contrib.auth import get_user_model
from core.models import NoteIndex, Resource, Topic

notes = list(NoteIndex.objects.order_by("relative_path"))
payload = {
    "topics": [
        list(row)
        for row in Topic.objects.order_by("slug").values_list("slug", "name")
    ],
    "resources": list(Resource.objects.order_by("id").values_list("title", flat=True)),
    "notes": [[note.relative_path, note.title, note.pk] for note in notes],
    "note_topics": {
        note.relative_path: sorted(topic.slug for topic in note.topics.all())
        for note in notes
    },
    "users": get_user_model().objects.count(),
}
print("DRILL_JSON=" + json.dumps(payload, ensure_ascii=False))
"""


def _query_django(env: dict[str, str]) -> dict[str, Any]:
    output = _run_manage(env, "shell", "-c", _DJANGO_QUERY)
    for line in output.splitlines():
        if line.startswith("DRILL_JSON="):
            return json.loads(line[len("DRILL_JSON="):])
    raise BackupError(f"未能从 Django shell 输出解析数据：\n{output[-1000:]}")


def _compare_django(payload: dict[str, Any], expected: dict[str, Any]) -> None:
    problems: list[str] = []
    django_notes = [[path, title] for path, title, _pk in payload["notes"]]
    if payload["topics"] != expected["topics"]:
        problems.append(f"主题不一致：Django={payload['topics']} SQL={expected['topics']}")
    if payload["resources"] != expected["resources"]:
        problems.append(
            f"资源不一致：Django={payload['resources']} SQL={expected['resources']}"
        )
    if django_notes != expected["notes"]:
        problems.append(f"笔记不一致：Django={django_notes} SQL={expected['notes']}")
    if payload["note_topics"] != expected["note_topics"]:
        problems.append(
            "笔记主题关联不一致："
            f"Django={payload['note_topics']} SQL={expected['note_topics']}"
        )
    if payload["users"] != expected["users"]:
        problems.append(f"用户数不一致：Django={payload['users']} SQL={expected['users']}")
    if problems:
        raise BackupError("恢复后的 Django 数据与快照数据库不一致：\n  - " + "\n  - ".join(problems))


def _body_probe(note_file: Path) -> str | None:
    """从恢复出来的 Markdown 正文取一段特征文本，用于确认页面确实读到正文。"""
    try:
        lines = note_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    index = 0
    if lines and lines[0].strip() == "---":
        for position in range(1, len(lines)):
            if lines[position].strip() == "---":
                index = position + 1
                break
    for line in lines[index:]:
        candidate = line.strip().lstrip("#").strip()
        if len(candidate) >= 4:
            return candidate[:12]
    return None


def _check_http(drill_dir: Path, payload: dict[str, Any], port: int) -> None:
    """用恢复数据在独立端口启动网站，检查首页、笔记列表、搜索与正文。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as exc:
            raise BackupError(f"端口 {port} 已被占用，无法启动演练服务：{exc}") from exc

    env = _restored_env(drill_dir)
    log_path = drill_dir / "server.log"
    log_handle = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [
            sys.executable,
            str(MANAGE_PY),
            "runserver",
            f"127.0.0.1:{port}",
            "--noreload",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + SERVER_START_TIMEOUT
        while True:
            if process.poll() is not None:
                raise BackupError(
                    f"演练服务器提前退出（退出码 {process.returncode}），日志：{log_path}"
                )
            try:
                status, home_body = _http_get(base + "/", timeout=1.0)
            except BackupError:
                status = 0
            if status:
                break
            if time.monotonic() > deadline:
                raise BackupError(
                    "等待演练服务器启动超时"
                    f"（{SERVER_START_TIMEOUT:.0f} 秒），日志：{log_path}"
                )
            time.sleep(0.5)

        if status != 200:
            raise BackupError(f"恢复后首页返回 {status}，日志：{log_path}")
        for slug, name in payload["topics"]:
            if name not in home_body:
                raise BackupError(f"恢复后首页缺少主题「{name}」（slug={slug}）")
        for title in payload["resources"]:
            if title not in home_body:
                raise BackupError(f"恢复后首页缺少资源「{title}」")

        status, notes_body = _http_get(base + "/notes/")
        if status != 200:
            raise BackupError(f"恢复后 /notes/ 返回 {status}，日志：{log_path}")
        for path, title, _pk in payload["notes"]:
            if title not in notes_body:
                raise BackupError(f"恢复后笔记列表缺少「{title}」（{path}）")

        if payload["notes"]:
            path, title, pk = payload["notes"][0]
            query = urllib.parse.quote(title)
            status, search_body = _http_get(f"{base}/notes/?q={query}")
            if status != 200 or title not in search_body:
                raise BackupError(f"恢复后搜索「{title}」失败（HTTP {status}）")
            status, detail_body = _http_get(f"{base}/notes/{pk}/")
            if status != 200 or title not in detail_body:
                raise BackupError(f"恢复后打开笔记「{title}」失败（HTTP {status}）")
            probe_text = _body_probe(drill_dir / "notes" / path)
            if probe_text and probe_text not in detail_body:
                raise BackupError(f"恢复后笔记正文未显示（期望包含「{probe_text}」）")
        print("      / 200，/notes/ 200，搜索与正文阅读正常")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log_handle.close()


def run_drill(
    backups_root: Path = DEFAULT_BACKUPS,
    snapshot: Path | None = None,
    port: int = 8001,
    keep: bool = True,
) -> Path:
    """备份 → 恢复到空目录 → 用恢复数据启动 → 校验 → 确认真实数据未变。"""
    live_before = _live_fingerprint(DEFAULT_DB, DEFAULT_NOTES)
    if snapshot is None:
        print("[1/6] 生成一致性备份 ...")
        snapshot_dir, manifest = create_backup(
            db_path=DEFAULT_DB,
            notes_root=DEFAULT_NOTES,
            backups_root=backups_root,
        )
    else:
        snapshot_dir = snapshot.resolve()
        print(f"[1/6] 校验指定快照：{snapshot_dir}")
        manifest_path = snapshot_dir / "manifest.json"
        if not manifest_path.is_file():
            raise BackupError(f"快照缺少 manifest.json：{snapshot_dir}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        verify_snapshot(snapshot_dir)
    print(f"      快照：{snapshot_dir}")
    print(
        "      数据库行数："
        f"{_format_counts(manifest['database'].get('row_counts', {}))}；"
        f"笔记 {manifest['notes']['count']} 个文件"
    )

    backups_root = backups_root.resolve()
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    drill_dir = backups_root / f"restore-drill-{stamp}"
    suffix = 1
    while drill_dir.exists():
        suffix += 1
        drill_dir = backups_root / f"restore-drill-{stamp}-{suffix}"

    print("[2/6] 恢复到空目录（不触碰真实数据）...")
    restore_report = restore_snapshot(snapshot_dir, drill_dir)
    print(f"      {drill_dir}（{restore_report['checked']} 个文件逐一校验）")

    env = _restored_env(drill_dir)
    print("[3/6] 用恢复数据运行 manage.py check ...")
    _run_manage(env, "check")
    print("      通过")

    print("[4/6] 用恢复数据读取主题、课程、笔记 ...")
    payload = _query_django(env)
    expected = _read_site_data(drill_dir / "db.sqlite3")
    _compare_django(payload, expected)
    print(
        f"      主题 {len(expected['topics'])} 个，"
        f"资源 {len(expected['resources'])} 个，"
        f"笔记 {len(expected['notes'])} 篇，用户 {expected['users']} 个"
    )

    print(f"[5/6] 在 127.0.0.1:{port} 启动并检查页面 ...")
    _check_http(drill_dir, payload, port)

    print("[6/6] 确认真实数据未被修改 ...")
    live_after = _live_fingerprint(DEFAULT_DB, DEFAULT_NOTES)
    if live_after != live_before:
        raise BackupError(
            "演练期间真实数据库或笔记的哈希发生变化；"
            "如果你同时在操作网站，请停止操作后重跑 drill"
        )
    print(f"      真实数据库与 {len(live_before['notes'])} 篇笔记的 SHA256 未变")

    if not keep:
        shutil.rmtree(drill_dir, ignore_errors=True)
        print("      已按 --no-keep 删除演练目录")
    print("演练通过。")
    return drill_dir


def _print_created(snapshot_dir: Path, manifest: dict[str, Any]) -> None:
    database = manifest["database"]
    print(f"已创建备份：{snapshot_dir}")
    print(
        f"  数据库：{database['file']}，{database['bytes']} 字节，"
        f"SHA256 {database['sha256'][:12]}…，"
        f"integrity_check={database['integrity_check']}"
    )
    print(f"  数据行：{_format_counts(database.get('row_counts', {}))}")
    notes = manifest["notes"]
    print(f"  笔记：{notes['count']} 个文件，{notes['bytes']} 字节")
    if manifest["skipped"]:
        print("  已跳过：" + "、".join(manifest["skipped"]))
    print("  校验文件：manifest.json、checksums.sha256")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="NeuroLab A4：SQLite 与 Markdown 笔记的一致性备份、复核与恢复演练"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser(
        "create", help="创建一次完整备份（数据库快照 + 笔记 + 清单）"
    )
    create.add_argument("--db", type=Path, default=DEFAULT_DB)
    create.add_argument("--notes", type=Path, default=DEFAULT_NOTES)
    create.add_argument("--backups", type=Path, default=DEFAULT_BACKUPS)

    verify = subparsers.add_parser("verify", help="按清单复核已有快照")
    verify.add_argument("snapshot", type=Path)

    restore = subparsers.add_parser(
        "restore", help="把快照恢复到空目录（拒绝覆盖任何现有数据）"
    )
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("--target", type=Path, required=True)

    drill = subparsers.add_parser(
        "drill", help="完整恢复演练：备份 → 恢复 → 启动 → 校验"
    )
    drill.add_argument(
        "--snapshot",
        type=Path,
        default=None,
        help="使用已有快照；省略则先新建一次备份",
    )
    drill.add_argument("--backups", type=Path, default=DEFAULT_BACKUPS)
    drill.add_argument("--port", type=int, default=8001)
    drill.add_argument("--no-keep", action="store_true", help="演练成功后删除恢复目录")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "create":
            snapshot_dir, manifest = create_backup(args.db, args.notes, args.backups)
            _print_created(snapshot_dir, manifest)
        elif args.command == "verify":
            report = verify_snapshot(args.snapshot)
            print(f"快照校验通过：{args.snapshot}")
            print(f"  文件：{report['checked']} 个（清单与 SHA256 全部一致）")
            print(f"  数据库行数：{_format_counts(report['row_counts'])}")
            if report["extras"]:
                print("  清单之外的文件（仅提示）：" + "、".join(report["extras"]))
        elif args.command == "restore":
            result = restore_snapshot(args.snapshot, args.target)
            print(f"已恢复到：{result['target']}")
            print(f"  文件：{result['checked']} 个逐一校验一致")
            print(f"  数据库行数：{_format_counts(result['row_counts'])}")
            print(f"  笔记：{result['notes']} 个文件")
        elif args.command == "drill":
            run_drill(
                backups_root=args.backups,
                snapshot=args.snapshot,
                port=args.port,
                keep=not args.no_keep,
            )
    except BackupError as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


