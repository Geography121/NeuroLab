"""与网站分离的个人实验命令行。"""
import argparse
import json
import os
import runpy
import subprocess
import sys

from . import FILES, checked, create, execute, snapshot, verify_snapshot, workspace


def editor_args(port):
    if not 1024 <= port <= 65535:
        raise ValueError("端口超出范围")
    return ["marimo", "edit", "notebook.py", "--headless", "--host", "127.0.0.1",
            "--port", str(port), "--token", "--no-sandbox"]


def main():
    parser = argparse.ArgumentParser(description="个人模拟副本，编辑和运行仅用于本人信任的代码。")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("new")
    for command in ("edit", "run", "show", "restore", "list"):
        part = commands.add_parser(command)
        part.add_argument("workspace")
        if command == "edit":
            part.add_argument("--port", type=int, default=2731)
        if command in ("show", "restore"):
            part.add_argument("version")
    args = parser.parse_args()
    if args.action == "new":
        print(create().name)
        return
    root = workspace(args.workspace)
    if args.action == "edit":
        for name in FILES:
            checked(root / "draft" / name).resolve(strict=True)
        os.chdir(root / "draft")
        sys.argv = editor_args(args.port)
        runpy.run_module("marimo", run_name="__main__")
        return
    if args.action == "list":
        for path in sorted(checked(root / "snapshots").iterdir()):
            try:
                verify_snapshot(path)
                print(path.name, json.loads((path / "manifest.json").read_bytes())["created_at"])
            except (ValueError, KeyError, OSError):
                print(path.name, "版本不完整")
        return
    if args.action == "run":
        path = execute(root)
    else:
        path = snapshot(root, args.version)
    if args.action == "restore":
        print(create(path).name)
        return
    result = verify_snapshot(path)
    print("个人模拟", path.name)
    print((path / "manifest.json").read_text(encoding="utf8"))
    print(json.dumps(result["inputs"], ensure_ascii=False))
    print(json.dumps(result["outputs"], ensure_ascii=False)[:500])
    print("完整个人结果", path.relative_to(root.parent) / "result.json")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"未完成，已有版本保持不变。{exc}") from exc
