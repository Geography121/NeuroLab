"""本人信任的 Python 在独立进程执行，版本回看只读取已核验的数据。"""
import json
from pathlib import Path
import re
from subprocess import CalledProcessError, TimeoutExpired
from uuid import uuid4

from . import BASE, LAB, checked, execute, verify_snapshot


class Studio:
    def __init__(self, base: Path):
        self.base = checked(base.absolute())
        if self.base == BASE or not self.base.is_relative_to(BASE):
            raise ValueError("工作台需要独立的个人实验目录")

    def template(self):
        return checked(LAB / "personal/notebook.py").read_text(encoding="utf8")

    def run(self, code: str, *, restore=None):
        if not isinstance(code, str) or not code.strip():
            raise ValueError("请填写 Python 代码。")
        try:
            source = code.encode("utf8")
        except UnicodeError:
            raise ValueError("请检查代码编码。") from None
        if len(source) > 256 * 1024:
            raise ValueError("代码不能超过 256 KiB。")
        try:
            compile(source, "notebook.py", "exec")
        except SyntaxError as exc:
            raise ValueError(f"请检查第 {exc.lineno or 1} 行附近的 Python 语法。") from None
        except (UnicodeError, ValueError, RecursionError):
            raise ValueError("请检查代码编码和嵌套层级。") from None
        model = (self.read(restore)["model"].encode("utf8") if restore is not None
                 else checked(LAB / "sim/lif.py").read_bytes())
        try:
            root = checked(self.base / ("personal-" + uuid4().hex))
            root.mkdir(parents=True)
            for name in ("draft", "attempts", "snapshots"):
                (root / name).mkdir()
            with (root / "draft/notebook.py").open("xb") as out:
                out.write(source)
            with (root / "draft/lif.py").open("xb") as out:
                out.write(model)
            path = execute(root, quiet=True)
        except TimeoutExpired:
            raise RuntimeError("运行超过 120 秒，未保存版本。") from None
        except CalledProcessError:
            raise RuntimeError(self._failure(root)) from None
        except Exception:
            raise RuntimeError("运行失败，请检查代码、personal_result 和存储空间。") from None
        return self._load(path)

    @staticmethod
    def _failure(root):
        try:
            path = next((root / "attempts").glob("*/error.json"))
            error = json.loads(checked(path).read_bytes())
            line, reason = error["line"], error["reason"]
            if reason in ("除零", "名称未定义", "类型错误", "取值错误", "缺少键",
                          "导入失败", "索引越界", "属性错误", "运行错误"):
                if type(line) is int and 0 < line < 300000:
                    return f"第 {line} 行{reason}，未保存版本。"
        except Exception:
            pass
        return "运行失败，请检查代码和 personal_result。"

    def _paths(self):
        for root in checked(self.base).glob("personal-*"):
            if re.fullmatch("personal-[0-9a-f]{32}", root.name):
                folder = root / "snapshots"
                if folder.resolve() == folder and folder.is_dir():
                    for path in folder.iterdir():
                        if re.fullmatch("[0-9a-f]{32}", path.name):
                            yield path

    @staticmethod
    def _load(path):
        try:
            result = verify_snapshot(path)
            manifest = json.loads(checked(path / "manifest.json").read_bytes())
            if not isinstance(manifest["created_at"], str):
                raise ValueError
            return dict(id=path.name, result=result, manifest=manifest,
                        code=checked(path / "notebook.py").read_bytes().decode("utf8"),
                        model=checked(path / "lif.py").read_bytes().decode("utf8"))
        except Exception:
            raise ValueError("个人版本不完整或校验失败。") from None

    def list_versions(self):
        versions = []
        for path in self._paths():
            try:
                created = self._load(path)["manifest"]["created_at"]
            except ValueError:
                created = ""
            versions.append(dict(id=path.name, created_at=created, ok=bool(created)))
        return sorted(versions, key=lambda item: item["created_at"], reverse=True)

    def read(self, key):
        if isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key):
            for path in self._paths():
                if path.name == key:
                    return self._load(path)
        raise ValueError("找不到该个人版本。")
