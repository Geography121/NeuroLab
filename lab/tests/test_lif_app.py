"""A6-3 正式 LIF 实验页面（marimo）的自动测试（标准库 unittest）。

运行：
    cd d:\\NeuroLab
    .venv-lab\\Scripts\\python.exe -m unittest discover -s lab/tests -t . -v

分组：
- SourceTest        页面源码只调用 `lab.sim.lif` 与 `lab.experiments.lif_run`，
                    没有第二套方程，也不自己写运行文件；所有显示值只读同一个快照；
- ExecutionTest     用 `marimo export html` 无浏览器执行全部单元格，
                    确认默认参数与回归参数（0.47 nA）下页面真的渲染出预期结果。

两个测试都不写 `data/runs/`：导出产物只落在临时目录（回归用例的副本放在
`data/` 下的临时目录，以便页面的 `parents[2]` 仍能定位仓库根）。
"""

from __future__ import annotations

import ast
import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
APP_PATH = REPO_ROOT / "lab" / "apps" / "lif_app.py"
MARIMO_AVAILABLE = importlib.util.find_spec("marimo") is not None


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    """收集源码里对 `name(...)` / `xxx.name(...)` 的调用节点。"""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == name:
            found.append(node)
        elif isinstance(func, ast.Attribute) and func.attr == name:
            found.append(node)
    return found


class SourceTest(unittest.TestCase):
    """静态检查：科学计算与落盘逻辑都不允许在页面里重复实现。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.source = APP_PATH.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source, filename=str(APP_PATH))

    def test_only_marimo_cells_are_defined(self) -> None:
        # 页面里只有 @app.cell 生成的 `_()` 函数；辅助逻辑应留在 lab/ 的模块里。
        names = {
            node.name
            for node in self.tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertEqual(names, {"_"})

    def test_imports_the_single_science_and_run_layer(self) -> None:
        modules = {
            node.module
            for node in ast.walk(self.tree)
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("lab.")
        }
        self.assertEqual(modules, {"lab.sim.lif", "lab.experiments.lif_run"})

    def test_preview_calls_simulate_once(self) -> None:
        [call] = _calls(self.tree, "simulate")
        self.assertEqual(len(call.args), 2)
        self.assertEqual({kw.arg for kw in call.keywords}, {"duration_ms", "dt_ms"})

    def test_save_calls_create_lif_run_once_with_keywords(self) -> None:
        [call] = _calls(self.tree, "create_lif_run")
        self.assertEqual(call.args, [])
        self.assertEqual(
            {kw.arg for kw in call.keywords},
            {"params", "current_na", "duration_ms", "dt_ms"},
        )

    def test_saving_needs_an_explicit_button_click(self) -> None:
        self.assertEqual(len(_calls(self.tree, "run_button")), 1)
        self.assertIn("save_button.value", self.source)

    def test_page_never_writes_files_by_itself(self) -> None:
        # 运行记录只能由 lif_run.create_lif_run 生成。
        for name in ("open", "savefig", "write_text", "write_bytes", "mkdir", "makedirs", "dump"):
            with self.subTest(name=name):
                self.assertEqual(_calls(self.tree, name), [])

    def test_no_second_lif_equation_in_the_page(self) -> None:
        for fragment in ("np.exp", "np.where", "np.clip", "-v_rest_mv"):
            with self.subTest(fragment=fragment):
                self.assertNotIn(fragment, self.source)

    def test_widget_inputs_are_read_once_per_run(self) -> None:
        # 滑块值只允许在生成快照的单元格里读取一次；曲线、关键结果与保存都只读快照。
        # 否则不同单元格可能拿到不同批次的输入，出现「spike 时刻 0.47 nA、放电率 0.41 nA」。
        self.assertEqual(self.source.count("float(current.value)"), 1)
        self.assertEqual(self.source.count("float(duration.value)"), 1)

    def test_snapshot_carries_all_displayed_metrics(self) -> None:
        for entry in (
            '"current_na": current_na',
            '"duration_ms": duration_ms',
            '"rate_hz": result.mean_rate_hz',
            '"analytic_rate_hz": analytic_rate_hz(params, current_na)',
            '"rheobase_current_na": rheobase_current_na(params)',
            '"v_inf_mv": steady_state_voltage_mv(params, current_na)',
        ):
            with self.subTest(entry=entry):
                self.assertIn(entry, self.source)

    def test_results_table_only_reads_the_snapshot(self) -> None:
        for node in self.tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            names = {
                child.id
                for child in ast.walk(node)
                if isinstance(child, ast.Name) and child.id == "results_view"
            }
            if not names:
                continue
            self.assertEqual([arg.arg for arg in node.args.args], ["mo", "snapshot"])
            return
        self.fail("没有找到生成 results_view 的单元格")


@unittest.skipUnless(MARIMO_AVAILABLE, "需要 .venv-lab 中的 marimo")
class ExecutionTest(unittest.TestCase):
    """无浏览器执行：`marimo export html` 会真正运行每个单元格。"""

    def test_exported_html_contains_default_results(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = pathlib.Path(temp_dir) / "lif_app.html"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "marimo",
                    "export",
                    "html",
                    str(APP_PATH),
                    "-o",
                    str(output),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=300,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            html = output.read_text(encoding="utf-8")

        # 默认参数（I = 0.5 nA、1000 ms、tau = 10 ms）下：63 次 spike、63.04 Hz。
        self.assertIn("63.04", html)
        self.assertIn("spike", html)
        self.assertIn("tau_m_ms", html)
        self.assertNotIn("Traceback", html)

    def test_exported_html_at_047_na_keeps_rates_consistent(self) -> None:
        # A6-3 验收回归：页面曾同时显示「55 次 spike、首个 spike 15.99 ms」（0.47 nA）
        # 与「37.58 Hz」（恰好是 0.41 nA 的结果），说明结果表混用了不同批次的输入。
        # 这里把电流滑块默认值改成 0.47 nA 后重跑整页：数值与解析放电率都必须为 55.59 Hz。
        source = APP_PATH.read_text(encoding="utf-8")
        self.assertEqual(source.count("value=0.5,"), 1)
        data_dir = REPO_ROOT / "data"
        data_dir.mkdir(exist_ok=True)
        # 页面用 __file__ 的 parents[2] 定位仓库根，副本必须放在仓库内两层目录下。
        with tempfile.TemporaryDirectory(dir=data_dir) as temp_dir:
            app_copy = pathlib.Path(temp_dir) / "lif_app.py"
            app_copy.write_text(
                source.replace("value=0.5,", "value=0.47,", 1), encoding="utf-8"
            )
            output = pathlib.Path(temp_dir) / "lif_app.html"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "marimo",
                    "export",
                    "html",
                    str(app_copy),
                    "-o",
                    str(output),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=300,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            html = output.read_text(encoding="utf-8")

        # I = 0.47 nA、1000 ms、默认 tau/threshold/t_ref：55 次 spike，
        # 首末间隔 17.9886 ms，数值与解析放电率都应为 55.59 Hz。
        # 会话 JSON 里的中文顿号会被转义，因此逐个检查时刻数字。
        for spike_time in ("15.99", "33.98", "51.97", "69.95", "87.94"):
            with self.subTest(spike_time=spike_time):
                self.assertIn(spike_time, html)
        self.assertGreaterEqual(html.count("55.59 Hz"), 2)
        self.assertNotIn("37.58", html)


if __name__ == "__main__":
    unittest.main()
