"""由个人实验命令行或本机工作台启动。"""
import json
import re
from pathlib import Path
import sys


def main():
    here = Path.cwd()
    base = Path(__file__).resolve().parents[2] / ".verify-neurolab"
    if (here.resolve() != here or not here.is_relative_to(base)
            or here.parent.name != "attempts"
            or not re.fullmatch("personal-[0-9a-f]{32}", here.parents[1].name)
            or not re.fullmatch("[0-9a-f]{32}", here.name)):
        raise ValueError("运行位置不属于个人实验")
    sys.path.insert(0, str(here))
    try:
        from notebook import app
        _, definitions = app.run()
        with (here / "result.json").open("x", encoding="utf8") as out:
            json.dump(definitions["personal_result"], out, ensure_ascii=False, allow_nan=False)
    except Exception as exc:
        if sys.argv[1:] == ["--studio"]:
            report_error(exc, here)
        raise


def report_error(exc, here):
    # 仅向工作台传递固定分类和草稿行号，不收集异常文本。
    seen = set()
    line = None
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        tb = exc.__traceback__
        while tb:
            if Path(tb.tb_frame.f_code.co_filename).name == "notebook.py":
                line = tb.tb_lineno
            tb = tb.tb_next
        reason = next((label for kind, label in (
            (ZeroDivisionError, "除零"), (NameError, "名称未定义"),
            (TypeError, "类型错误"), (ValueError, "取值错误"),
            (KeyError, "缺少键"), (ImportError, "导入失败"),
            (IndexError, "索引越界"), (AttributeError, "属性错误"),
        ) if isinstance(exc, kind)), "运行错误")
        exc = exc.__cause__
    with (here / "error.json").open("x", encoding="utf8") as out:
        json.dump(dict(line=line, reason=reason), out)


if __name__ == "__main__":
    main()
