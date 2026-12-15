"""P2-1 f-I Sweep（一维 `current_na` 扫描）的自动测试（标准库 unittest）。

运行：
    cd d:\\NeuroLab
    .venv-lab\\Scripts\\python.exe -m unittest discover -s lab/tests -t . -v

分组：
- SweepArtifactTest    一条 Sweep 产生完整的 sweep.json / fi_curve.png 并可互相对应；
- RateSemanticsTest    0 / 1 / 2 / 多 spike 下 rate_status 与两个 rate 字段的语义；
- SweepIdentityTest    不覆盖旧 Sweep、非法网格在写盘前被拒绝；
- ReproducibilityTest  同输入同摘要、verify 能发现篡改、缺失与多余文件；
- FailureCleanupTest   中途失败不留伪完整 Sweep，也不留 .staging-*；
- CliTest              命令行 run / verify 的退出码与输出；
- IsolationTest        不 import Django、不复制 LIF 方程、默认根目录在 data/sweeps。

所有测试只使用临时目录，不会写入真实 `data/sweeps/`。
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import pathlib
import struct
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from lab.experiments import lif_sweep
from lab.sim.lif import LIFParams, analytic_rate_hz, simulate

_MODEL_SOURCE = (
    pathlib.Path(lif_sweep.__file__).resolve().parents[2] / "lab" / "sim" / "lif.py"
)

_POINT_FIELDS = {
    "current_na",
    "spike_count",
    "window_rate_hz",
    "steady_state_rate_hz",
    "rate_status",
    "analytic_rate_hz",
}


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _png_size(path: pathlib.Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    return struct.unpack(">II", header[16:24])


class _SweepTestBase(unittest.TestCase):
    """每个测试使用独立的临时 Sweep 根目录。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.sweeps_root = self.root / "sweeps"
        self.sweeps_root.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _create(self, **kwargs: object) -> lif_sweep.LIFSweepRecord:
        kwargs.setdefault("currents", (0.3, 0.4, 0.5))
        kwargs.setdefault("duration_ms", 200.0)
        kwargs.setdefault("sweeps_root", self.sweeps_root)
        return lif_sweep.create_lif_sweep(**kwargs)

    @staticmethod
    def _load(path: pathlib.Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write(path: pathlib.Path, payload: dict) -> None:
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    def _sweep_dirs(self) -> list[pathlib.Path]:
        return sorted(path for path in self.sweeps_root.iterdir() if path.is_dir())


class SweepArtifactTest(_SweepTestBase):
    """一条 Sweep 必须产生可相互对应的 JSON 与 PNG。"""

    def test_create_sweep_writes_complete_artifact_set(self) -> None:
        record = self._create()
        self.assertTrue(record.sweep_dir.is_dir())
        self.assertEqual(
            sorted(path.name for path in record.sweep_dir.iterdir()),
            [lif_sweep.SWEEP_FIGURE_NAME, lif_sweep.SWEEP_JSON_NAME],
        )
        self.assertEqual(record.sweep_dir.name, record.sweep_id)
        self.assertRegex(record.sweep_id, r"^[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}$")
        self.assertEqual(record.n_points, 3)
        self.assertEqual(record.spike_counts, (0, 6, 12))
        self.assertEqual(
            record.rate_statuses,
            (
                lif_sweep.RATE_STATUS_NO_SPIKE,
                lif_sweep.RATE_STATUS_OK,
                lif_sweep.RATE_STATUS_OK,
            ),
        )

        document = self._load(record.sweep_json)
        self.assertEqual(document["schema_version"], lif_sweep.SWEEP_SCHEMA_VERSION)
        self.assertEqual(document["sweep_id"], record.sweep_id)
        self.assertEqual(document["model"]["id"], lif_sweep.MODEL_ID)
        self.assertEqual(document["model"]["source_sha256"], _sha256(_MODEL_SOURCE))
        self.assertEqual(document["scanned_parameter"]["values"], [0.3, 0.4, 0.5])
        self.assertEqual(document["scanned_parameter"]["n_points"], 3)
        self.assertEqual(document["fixed"]["duration_ms"], 200.0)
        self.assertEqual(document["fixed"]["n_steps"], 2000)
        self.assertEqual(document["fixed"]["initial_voltage_mv"], -70.0)
        self.assertEqual(len(document["points"]), 3)

        figure = document["artifacts"]["figure"]
        self.assertEqual(figure["path"], lif_sweep.SWEEP_FIGURE_NAME)
        self.assertEqual(figure["sha256"], _sha256(record.figure_png))
        self.assertEqual(figure["width_px"], 1080)
        self.assertEqual(figure["height_px"], 630)
        self.assertEqual(_png_size(record.figure_png), (1080, 630))

        self.assertEqual(document["reproducibility"]["spec_sha256"], record.spec_sha256)
        self.assertEqual(
            document["reproducibility"]["result_sha256"], record.result_sha256
        )
        self.assertIn("lif_sweep verify", document["reproducibility"]["verify_command"])

    def test_points_match_the_single_simulation_api(self) -> None:
        record = self._create()
        document = self._load(record.sweep_json)
        params = LIFParams()
        for point, current in zip(document["points"], (0.3, 0.4, 0.5)):
            self.assertEqual(set(point), _POINT_FIELDS)
            expected = simulate(params, current, duration_ms=200.0)
            self.assertEqual(point["current_na"], current)
            self.assertEqual(point["spike_count"], expected.spike_count)
            self.assertEqual(
                point["window_rate_hz"], 1000.0 * expected.spike_count / 200.0
            )
            if expected.spike_count >= 2:
                self.assertEqual(point["steady_state_rate_hz"], expected.mean_rate_hz)
            else:
                self.assertIsNone(point["steady_state_rate_hz"])
            self.assertEqual(point["analytic_rate_hz"], analytic_rate_hz(params, current))

    def test_sweep_json_is_utf8_and_free_of_non_finite_numbers(self) -> None:
        record = self._create()
        text = record.sweep_json.read_text(encoding="utf-8")
        self.assertIn("漏电积分-放电", text)
        for token in ("NaN", "Infinity", "-Infinity"):
            self.assertNotIn(token, text)


class RateSemanticsTest(_SweepTestBase):
    """0 / 1 / 2 / 多 spike 的 rate 语义必须是「不足就说不足」，不能冒充 0 Hz。"""

    def _points(self, record: lif_sweep.LIFSweepRecord) -> list[dict]:
        return self._load(record.sweep_json)["points"]

    def test_no_spike_points_have_null_steady_state_rate(self) -> None:
        record = self._create(currents=(0.0, 0.2))
        for point in self._points(record):
            self.assertEqual(point["spike_count"], 0)
            self.assertEqual(point["rate_status"], lif_sweep.RATE_STATUS_NO_SPIKE)
            self.assertEqual(point["window_rate_hz"], 0.0)
            self.assertIsNone(point["steady_state_rate_hz"])
            self.assertEqual(point["analytic_rate_hz"], 0.0)

    def test_rheobase_current_is_exactly_subthreshold(self) -> None:
        params = LIFParams()
        rheobase = lif_sweep.rheobase_current_na(params)
        record = self._create(currents=(rheobase,))
        point = self._points(record)[0]
        self.assertEqual(point["spike_count"], 0)
        self.assertEqual(point["rate_status"], lif_sweep.RATE_STATUS_NO_SPIKE)
        self.assertIsNone(point["steady_state_rate_hz"])

    def test_single_spike_is_insufficient_not_zero(self) -> None:
        # 20 ms、0.5 nA 只放出 1 个 spike；此时 mean_rate_hz 本身是 0.0，
        # 直接写成稳态率会与「真的不放电」混淆，所以必须写 null。
        result = simulate(LIFParams(), 0.5, duration_ms=20.0)
        self.assertEqual(result.spike_count, 1)
        self.assertEqual(result.mean_rate_hz, 0.0)

        record = self._create(currents=(0.5,), duration_ms=20.0)
        point = self._points(record)[0]
        self.assertEqual(point["spike_count"], 1)
        self.assertEqual(
            point["rate_status"], lif_sweep.RATE_STATUS_INSUFFICIENT
        )
        self.assertEqual(point["window_rate_hz"], 50.0)
        self.assertIsNone(point["steady_state_rate_hz"])
        self.assertGreater(point["analytic_rate_hz"], 0.0)

    def test_two_spikes_are_enough_for_ok(self) -> None:
        result = simulate(LIFParams(), 0.4, duration_ms=60.0)
        self.assertEqual(result.spike_count, 2)

        record = self._create(currents=(0.4,), duration_ms=60.0)
        point = self._points(record)[0]
        self.assertEqual(point["rate_status"], lif_sweep.RATE_STATUS_OK)
        self.assertEqual(point["steady_state_rate_hz"], result.mean_rate_hz)
        self.assertEqual(point["window_rate_hz"], 1000.0 * 2 / 60.0)

    def test_ok_status_always_carries_a_numeric_steady_rate(self) -> None:
        record = self._create(currents=(0.4, 0.6, 0.8, 1.0))
        points = self._points(record)
        self.assertTrue(any(p["spike_count"] >= 2 for p in points))
        for point in points:
            if point["rate_status"] == lif_sweep.RATE_STATUS_OK:
                self.assertIsNotNone(point["steady_state_rate_hz"])
                self.assertNotEqual(point["steady_state_rate_hz"], 0.0)
                self.assertGreater(point["window_rate_hz"], 0.0)
            else:
                self.assertIsNone(point["steady_state_rate_hz"])


class SweepIdentityTest(_SweepTestBase):
    """Sweep 不可覆盖；非法输入必须在校验阶段就被拒绝，且不留下任何目录。"""

    def test_each_sweep_gets_new_directory_and_previous_sweep_is_unchanged(
        self,
    ) -> None:
        first = self._create()
        first_bytes = first.sweep_json.read_bytes()
        second = self._create()
        self.assertNotEqual(first.sweep_id, second.sweep_id)
        self.assertEqual(len(self._sweep_dirs()), 2)
        self.assertEqual(first.sweep_json.read_bytes(), first_bytes)

    def test_existing_explicit_sweep_id_is_rejected_without_overwrite(self) -> None:
        created = datetime(2026, 1, 1, tzinfo=timezone.utc)
        sweep_id = "20260101T000000000000Z-abcdef12"
        first = self._create(sweep_id=sweep_id, created_at=created)
        first_bytes = first.sweep_json.read_bytes()
        with self.assertRaises(lif_sweep.SweepExistsError):
            self._create(sweep_id=sweep_id, created_at=created)
        self.assertEqual(first.sweep_json.read_bytes(), first_bytes)
        self.assertEqual(len(self._sweep_dirs()), 1)

    def test_invalid_sweep_id_is_rejected_before_writing(self) -> None:
        with self.assertRaises(ValueError):
            self._create(sweep_id="not-a-sweep-id")
        self.assertEqual(self._sweep_dirs(), [])

    def test_explicit_created_at_requires_timezone(self) -> None:
        with self.assertRaises(ValueError):
            self._create(created_at=datetime(2026, 1, 1))
        self.assertEqual(self._sweep_dirs(), [])

    def test_invalid_grids_are_rejected_without_creating_a_sweep(self) -> None:
        too_many = tuple(round(0.01 * index, 2) for index in range(101))
        cases = {
            "空网格": [],
            "重复点": [0.1, 0.1],
            "乱序": [0.2, 0.1],
            "非数值": [0.1, "0.2"],
            "布尔值": [True],
            "NaN": [float("nan")],
            "无穷": [float("inf")],
            "超出保守窗口": [10.5],
            "点数超上限": too_many,
        }
        for label, currents in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    self._create(currents=currents)
                self.assertEqual(self._sweep_dirs(), [])

    def test_total_step_budget_is_enforced_before_simulating(self) -> None:
        # 1e6 ms / 0.1 ms = 1e7 步，单点就超过 2e6 步上限。
        with self.assertRaises(ValueError) as caught:
            self._create(currents=(0.4,), duration_ms=1_000_000.0)
        self.assertIn("上限", str(caught.exception))
        self.assertEqual(self._sweep_dirs(), [])

    def test_grid_expression_expands_inclusively(self) -> None:
        grid = lif_sweep.current_grid_from_expression(
            "0.1:0.5:0.1", duration_ms=20.0, dt_ms=0.1
        )
        self.assertEqual(grid, (0.1, 0.2, 0.3, 0.4, 0.5))

    def test_grid_expression_rejects_bad_input(self) -> None:
        cases = {
            "段数不对": "0.1:0.5",
            "空段": "0.1::0.1",
            "非数值": "a:0.5:0.1",
            "步长为零": "0.1:0.5:0",
            "终点小于起点": "0.5:0.1:0.1",
            "点数超上限": "0.0:10.0:0.01",
        }
        for label, expression in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    lif_sweep.current_grid_from_expression(
                        expression, duration_ms=20.0, dt_ms=0.1
                    )


class ReproducibilityTest(_SweepTestBase):
    """同输入必须同摘要；verify 必须能发现问题而不是照样通过。"""

    def test_same_inputs_produce_identical_hashes(self) -> None:
        first = self._create(created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        second = self._create(created_at=datetime(2026, 1, 2, tzinfo=timezone.utc))
        self.assertNotEqual(first.sweep_id, second.sweep_id)
        self.assertEqual(first.spec_sha256, second.spec_sha256)
        self.assertEqual(first.result_sha256, second.result_sha256)
        self.assertEqual(
            self._load(first.sweep_json)["points"],
            self._load(second.sweep_json)["points"],
        )

    def test_default_sweep_verifies(self) -> None:
        record = self._create()
        report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.failed_checks, ())
        self.assertIn("point_summaries_recomputed", report.checks)
        self.assertIn("figure_sha256", report.checks)

    def test_verify_accepts_sweep_json_path(self) -> None:
        record = self._create()
        report = lif_sweep.verify_lif_sweep(record.sweep_json)
        self.assertTrue(report.ok, report.errors)

    def test_verify_detects_tampered_point_summary(self) -> None:
        record = self._create()
        document = self._load(record.sweep_json)
        document["points"][1]["spike_count"] += 1
        self._write(record.sweep_json, document)
        report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertIn("point_summaries_recomputed", report.failed_checks)
        self.assertIn("reproducibility_hashes", report.failed_checks)

    def test_verify_detects_tampered_analytic_rate(self) -> None:
        record = self._create()
        document = self._load(record.sweep_json)
        document["points"][2]["analytic_rate_hz"] += 1.0
        self._write(record.sweep_json, document)
        report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertIn("point_summaries_recomputed", report.failed_checks)

    def test_verify_detects_edited_parameters(self) -> None:
        record = self._create()
        document = self._load(record.sweep_json)
        document["model"]["parameters"]["tau_m_ms"] = 12.0
        self._write(record.sweep_json, document)
        report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertIn("reproducibility_hashes", report.failed_checks)
        self.assertIn("point_summaries_recomputed", report.failed_checks)

    def test_verify_detects_tampered_figure(self) -> None:
        record = self._create()
        with record.figure_png.open("ab") as handle:
            handle.write(b"tampered")
        report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertIn("figure_sha256", report.failed_checks)

    def test_verify_detects_unexpected_extra_file(self) -> None:
        record = self._create()
        (record.sweep_dir / "notes.txt").write_text("追加内容", encoding="utf-8")
        report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertIn("files_only_expected", report.failed_checks)

    def test_verify_detects_changed_model_source(self) -> None:
        record = self._create()
        with mock.patch.object(lif_sweep, "_sha256_file", return_value="0" * 64):
            report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertIn("model_source_unchanged", report.failed_checks)

    def test_verify_reports_resimulation_failure_instead_of_crashing(self) -> None:
        record = self._create()
        with mock.patch.object(
            lif_sweep, "simulate", side_effect=RuntimeError("阈值穿越求解失败")
        ):
            report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertIn("point_summaries_recomputed", report.failed_checks)
        self.assertTrue(report.errors)

    def test_verify_reports_missing_sweep_json_instead_of_crashing(self) -> None:
        record = self._create()
        record.sweep_json.unlink()
        report = lif_sweep.verify_lif_sweep(record.sweep_dir)
        self.assertFalse(report.ok)
        self.assertEqual(report.checks, {"sweep_json_exists": False})
        self.assertTrue(report.errors)


class FailureCleanupTest(_SweepTestBase):
    """中途失败不得留下伪完整的 Sweep 或 .staging-* 残骸。"""

    def _assert_root_is_clean(self) -> None:
        self.assertEqual(list(self.sweeps_root.iterdir()), [])

    def test_simulation_failure_leaves_no_sweep_directory(self) -> None:
        with mock.patch.object(lif_sweep, "simulate", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self._create()
        self._assert_root_is_clean()

    def test_figure_failure_leaves_no_sweep_directory(self) -> None:
        with mock.patch.object(
            lif_sweep, "_write_figure_png", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                self._create()
        self._assert_root_is_clean()


class CliTest(_SweepTestBase):
    """命令行入口应能创建一条 Sweep 并复查它。"""

    def test_cli_run_then_verify(self) -> None:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = lif_sweep.main(
                [
                    "run",
                    "--grid",
                    "0.3:0.5:0.1",
                    "--duration-ms",
                    "200",
                    "--sweeps-root",
                    str(self.sweeps_root),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("Sweep 已保存", stdout.getvalue())
        sweep_dirs = self._sweep_dirs()
        self.assertEqual(len(sweep_dirs), 1)

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = lif_sweep.main(["verify", str(sweep_dirs[0])])
        self.assertEqual(code, 0)
        output = stdout.getvalue()
        self.assertIn("结论：全部检查通过", output)
        self.assertIn("[通过] point_summaries_recomputed", output)

    def test_cli_verify_returns_failure_exit_code(self) -> None:
        record = self._create()
        with record.figure_png.open("ab") as handle:
            handle.write(b"tampered")
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = lif_sweep.main(["verify", str(record.sweep_dir)])
        self.assertEqual(code, 1)
        self.assertIn("[失败] figure_sha256", stdout.getvalue())

    def test_cli_verify_reports_missing_sweep(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = lif_sweep.main(["verify", str(self.sweeps_root / "missing")])
        self.assertEqual(code, 1)
        self.assertIn("[失败] sweep_json_exists", stdout.getvalue())
        self.assertIn("结论：复查未通过", stderr.getvalue())

    def test_cli_run_rejects_bad_grid(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = lif_sweep.main(
                [
                    "run",
                    "--grid",
                    "0.5:0.1:0.1",
                    "--sweeps-root",
                    str(self.sweeps_root),
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("失败", stderr.getvalue())
        self.assertEqual(self._sweep_dirs(), [])

    def test_cli_run_reports_simulation_failure(self) -> None:
        stderr = io.StringIO()
        with mock.patch.object(
            lif_sweep, "simulate", side_effect=RuntimeError("阈值穿越求解失败")
        ):
            with contextlib.redirect_stderr(stderr):
                code = lif_sweep.main(
                    [
                        "run",
                        "--grid",
                        "0.4:0.5:0.1",
                        "--duration-ms",
                        "20",
                        "--sweeps-root",
                        str(self.sweeps_root),
                    ]
                )
        self.assertEqual(code, 1)
        self.assertIn("失败", stderr.getvalue())
        self.assertEqual(self._sweep_dirs(), [])

    def test_cli_requires_a_subcommand(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as caught:
                lif_sweep.main([])
        self.assertEqual(caught.exception.code, 2)


class IsolationTest(unittest.TestCase):
    """实验层不得引入 Django，也不得复制 LIF 方程。"""

    def test_sweep_module_does_not_import_django(self) -> None:
        source = pathlib.Path(lif_sweep.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import django", source)
        self.assertNotIn("from django", source)
        self.assertNotIn("DJANGO_SETTINGS_MODULE", source)

    def test_sweep_module_reuses_the_single_lif_implementation(self) -> None:
        source = pathlib.Path(lif_sweep.__file__).read_text(encoding="utf-8")
        self.assertIn("from lab.sim.lif import", source)
        self.assertNotIn("def simulate(", source)
        self.assertNotIn("np.exp", source)
        self.assertNotIn("math.exp", source)

    def test_sweep_module_does_not_create_runs(self) -> None:
        source = pathlib.Path(lif_sweep.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import lif_run", source)
        self.assertNotIn("create_lif_run(", source)

    def test_default_sweeps_root_lives_under_data(self) -> None:
        self.assertEqual(lif_sweep.DEFAULT_SWEEPS_ROOT.name, "sweeps")
        self.assertEqual(lif_sweep.DEFAULT_SWEEPS_ROOT.parent.name, "data")

    def test_protective_limits_are_documented_values(self) -> None:
        self.assertEqual(lif_sweep.MAX_GRID_POINTS, 100)
        self.assertEqual(lif_sweep.MAX_TOTAL_STEPS, 2_000_000)
        self.assertEqual(lif_sweep.MAX_ABSOLUTE_CURRENT_NA, 10.0)


if __name__ == "__main__":
    unittest.main()
