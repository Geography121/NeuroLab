"""隔离个人笔记本。只从命令行执行本人信任的代码，核查版本不执行代码。"""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
from uuid import uuid4

LAB = Path(__file__).resolve().parents[1]
ROOT = LAB.parent
BASE = ROOT / ".verify-neurolab"
FILES = ("notebook.py", "lif.py")
SCHEMA = "neurolab.personal/1"


def checked(path):
    if path.resolve() != path or not path.is_relative_to(ROOT):
        raise ValueError("拒绝读取项目外或重定向的路径")
    return path


def workspace(name):
    if not re.fullmatch(r"personal-[0-9a-f]{32}", name):
        raise ValueError("无效的个人副本标识")
    return checked(BASE / name)


def create(source=None):
    checked(BASE).mkdir(exist_ok=True)
    root = workspace("personal-" + uuid4().hex)
    root.mkdir()
    draft = root / "draft"
    draft.mkdir()
    (root / "snapshots").mkdir()
    (root / "attempts").mkdir()
    if source:
        verify_snapshot(source)
    for name in FILES:
        original = source / name if source else LAB / ("sim/lif.py" if name == "lif.py" else "personal/notebook.py")
        with (draft / name).open("xb") as target:
            target.write(checked(original).read_bytes())
    return root


def digest(path):
    return sha256(checked(path).read_bytes()).hexdigest()


def validate_result(value):
    if not isinstance(value, dict) or not all(isinstance(value.get(k), dict) and value[k]
                                              for k in ("inputs", "outputs")):
        raise ValueError("个人输出必须包含 inputs 和 outputs")
    json.dumps(value, allow_nan=False)
    return value


def verify_snapshot(path):
    """只读核验。支持在项目内的隔离恢复目录校验，返回原始个人结果。"""
    path = checked(Path(path).absolute())
    record = json.loads(checked(path / "manifest.json").read_bytes())
    if (not isinstance(record, dict) or record.get("schema") != SCHEMA or record.get("kind") != "personal"
            or record.get("id") != path.name or not re.fullmatch("[0-9a-f]{32}", path.name)
            or not isinstance(record.get("environment"), dict) or not record.get("created_at")
            or not isinstance(record.get("sha256"), dict)
            or not all(record["environment"].get(field) for field in ("python", "system", "numpy", "marimo"))):
        raise ValueError("个人版本信息不完整")
    for name in (*FILES, "result.json"):
        if digest(path / name) != record["sha256"].get(name):
            raise ValueError("个人版本校验失败 " + name)
    return validate_result(json.loads((path / "result.json").read_bytes()))


def snapshot(root, key):
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("无效的个人运行标识")
    return checked(root / "snapshots" / key)


def execute(root, *, quiet=False):
    key = uuid4().hex
    trial = checked(root / "attempts" / key)
    trial.mkdir()
    for name in FILES:
        with (trial / name).open("xb") as dest:
            dest.write(checked(root / "draft" / name).read_bytes())
    hashes = {name: digest(trial / name) for name in FILES}
    # 从刚复制的字节启动独立解释器，编辑器缓存及后续改动均不参与。
    command = [sys.executable, "-I", "-B", LAB / "personal/worker.py"]
    if quiet:
        command.append("--studio")
    subprocess.run(command,
                   cwd=trial, check=True, timeout=120,
                   stdin=subprocess.DEVNULL if quiet else None,
                   stdout=subprocess.DEVNULL if quiet else None,
                   stderr=subprocess.DEVNULL if quiet else None)
    if any(digest(trial / name) != hashes[name] for name in FILES):
        raise ValueError("执行期间代码已改变，请检查个人代码")
    hashes["result.json"] = digest(trial / "result.json")
    # 服务进程的标准输入由停机管道占用。只读同一解释器的安装元数据，
    # 避免再次初始化笔记本运行时，个人模块只在执行子进程里加载。
    from importlib.metadata import version
    record = dict(schema=SCHEMA, kind="personal", id=key, sha256=hashes,
                  created_at=datetime.now(timezone.utc).isoformat(),
                  environment=dict(python=platform.python_version(), system=platform.system(),
                                   machine=platform.machine(), marimo=version("marimo"),
                                   numpy=version("numpy")))
    with (trial / "manifest.json").open("x", encoding="utf8") as out:
        json.dump(record, out, indent=2)
    verify_snapshot(trial)
    target = snapshot(root, key)
    trial.rename(target)
    return target
