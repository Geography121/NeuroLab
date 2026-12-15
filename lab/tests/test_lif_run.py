"""A6-2 运行记录与结果保存的自动测试（标准库 unittest）。

运行：
    cd d:\\NeuroLab
    .venv-lab\\Scripts\\python.exe -m unittest discover -s lab/tests -t . -v

分组：
- RunArtifactTest        一次运行产生完整、互相可对应的 JSON / PNG；
- RunIdentityTest        每次新 run-id、不覆盖旧实验、非法 run-id 拒绝；
- ReproducibilityTest    同参数摘要一致、verify 能发现篡改；
- FailureCleanupTest     中途失败不留下伪完整运行；
- CliTest                命令行 run / verify 可用；
- IsolationTest          不 import Django、默认根目录在 data/runs。

所有测试只使用临时目录，不会写入真实 `data/runs/`，也不依赖 Django。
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
from unittest import mock

import numpy as np

from lab.experiments import lif_run
from lab.sim.lif import LIFParams, LIFResult, simulate


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _png_size(path: pathlib.Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    return struct.unpack(">II", header[16:24])


class _RunTestBase(unittest.TestCase):
    """每个测试使用独立的临时产物根目录。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.runs_root = self.root / "runs"
        self.runs_root.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _create(self, **kwargs: object) -> lif_run.LIFRunRecord:
        kwargs.setdefault("duration_ms", 40.0)
        kwargs.setdefault("runs_root", self.runs_root)
        return lif_run.create_lif_run(**kwargs)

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

    def _run_dirs(self) -> list[pathlib.Path]:
        return sorted(path for path in self.runs_root.iterdir() if path.is_dir())


class RunArtifactTest(_RunTestBase):
    """一次运行必须产生可相互对应的 run.json / trace.json / PNG。"""

    def test_create_run_writes_complete_artifact_set(self) -> None:
        record = self._create(duration_ms=60.0)
        self.assertTrue(record.run_dir.is_dir())
        self.assertEqual(
            sorted(path.name for path in record.run_dir.iterdir()),
            ["membrane_potential.png", "run.json", "trace.json"],
        )
        self.assertEqual(record.run_dir.name, record.run_id)
        self.assertRegex(record.run_id, r"^[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}$")

        document = self._load(record.run_json)
        trace = self._load(record.trace_json)
        self.assertEqual(document["schema_version"], lif_run.RUN_SCHEMA_VERSION)
        self.assertEqual(trace["schema_version"], lif_run.TRACE_SCHEMA_VERSION)
        self.assertEqual(document["run_id"], record.run_id)
        self.assertEqual(trace["run_id"], record.run_id)
        self.assertEqual(trace["model_id"], lif_run.MODEL_ID)

        expected = simulate(LIFParams(), 0.5, duration_ms=60.0)
        self.assertEqual(document["analysis"]["spike_count"], expected.spike_count)
        self.assertEqual(trace["n_samples"], expected.t_ms.size)
        np.testing.assert_array_equal(
            np.asarray(trace["t_ms"], dtype=float), expected.t_ms
        )
        np.testing.assert_array_equal(
            np.asarray(trace["v_mv"], dtype=float), expected.v_mv
        )
        np.testing.assert_array_equal(
            np.asarray(document["analysis"]["spike_times_ms"], dtype=float),
            expected.spike_times_ms,
        )

        registry = document["artifacts"]
        self.assertEqual(registry["trace"]["path"], "trace.json")
        self.assertEqual(registry["trace"]["sha256"], _sha256(record.trace_json))
        self.assertEqual(registry["figure"]["path"], "membrane_potential.png")
        self.assertEqual(registry["figure"]["sha256"], _sha256(record.figure_png))

    def test_run_json_records_parameters_units_and_seed_state(self) -> None:
        record = self._create()
        document = self._load(record.run_json)
        model = document["model"]
        self.assertEqual(model["id"], "lif")
        self.assertEqual(model["implementation"], "lab.sim.lif")
        self.assertEqual(
            model["parameters"],
            {
                "tau_m_ms": 10.0,
                "r_m_mohm": 40.0,
                "v_rest_mv": -70.0,
                "v_threshold_mv": -55.0,
                "v_reset_mv": -70.0,
                "t_refractory_ms": 2.0,
            },
        )
        self.assertEqual(model["units"]["voltage"], "mV")
        self.assertEqual(len(model["source_sha256"]), 64)
        self.assertRegex(model["source_sha256"], r"^[0-9a-f]{64}$")

        simulation = document["simulation"]
        self.assertEqual(simulation["duration_ms"], 40.0)
        self.assertEqual(simulation["dt_ms"], 0.1)
        self.assertEqual(simulation["n_steps"], 400)
        self.assertEqual(simulation["n_samples"], 401)
        self.assertEqual(simulation["input"]["kind"], "constant")
        self.assertEqual(simulation["input"]["current_na"], 0.5)
        self.assertIs(simulation["input"]["stochastic"], False)
        self.assertIsNone(simulation["input"]["seed"])
        self.assertEqual(simulation["input"]["random_process"], "none")
        self.assertIn("seed 不适用", simulation["input"]["seed_note"])

        reproducibility = document["reproducibility"]
        self.assertIs(reproducibility["deterministic"], True)
        self.assertIs(reproducibility["seed_required"], False)
        self.assertIsNone(reproducibility["seed"])
        self.assertIs(reproducibility["repeat_check"]["identical"], True)
        self.assertEqual(reproducibility["repeat_check"]["repeat_count"], 1)
        self.assertEqual(reproducibility["repeat_check"]["compared_traces"], 2)
        self.assertIn("verify", reproducibility["verify_command"])

    def test_trace_json_is_finite_and_utf8(self) -> None:
        record = self._create()
        trace_text = record.trace_json.read_text(encoding="utf-8")
        run_text = record.run_json.read_text(encoding="utf-8")
        for token in ("NaN", "Infinity", "-Infinity"):
            self.assertNotIn(token, trace_text)
            self.assertNotIn(token, run_text)
        self.assertIn("漏电积分", run_text)
        trace = json.loads(trace_text)
        self.assertEqual(len(trace["t_ms"]), len(trace["v_mv"]))
        self.assertTrue(np.all(np.isfinite(trace["t_ms"])))
        self.assertTrue(np.all(np.isfinite(trace["v_mv"])))

    def test_png_contains_run_id_and_declared_dimensions(self) -> None:
        record = self._create()
        document = self._load(record.run_json)
        figure = document["artifacts"]["figure"]
        png = record.figure_png.read_bytes()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(
            _png_size(record.figure_png),
            (figure["width_px"], figure["height_px"]),
        )
        self.assertIn(b"run_id=" + record.run_id.encode("ascii"), png)


class RunIdentityTest(_RunTestBase):
    """每次运行的目录必须唯一，且绝不覆盖已有结果。"""

    def test_each_run_gets_new_directory_and_previous_run_is_unchanged(self) -> None:
        first = self._create(duration_ms=20.0)
        before = {
            "trace": _sha256(first.trace_json),
            "figure": _sha256(first.figure_png),
            "run": _sha256(first.run_json),
        }
        second = self._create(duration_ms=20.0)

        self.assertNotEqual(first.run_id, second.run_id)
        self.assertEqual(
            [path.name for path in self._run_dirs()],
            sorted([first.run_id, second.run_id]),
        )
        self.assertEqual(_sha256(first.trace_json), before["trace"])
        self.assertEqual(_sha256(first.figure_png), before["figure"])
        self.assertEqual(_sha256(first.run_json), before["run"])
        self.assertTrue(lif_run.verify_lif_run(first.run_dir).ok)
        self.assertTrue(lif_run.verify_lif_run(second.run_dir).ok)

    def test_existing_explicit_run_id_is_rejected_without_overwrite(self) -> None:
        fixed_id = "20261108T010203123456Z-abcdef01"
        record = self._create(run_id=fixed_id)
        before = {path.name: _sha256(path) for path in record.run_dir.iterdir()}

        with self.assertRaises(lif_run.RunExistsError):
            self._create(run_id=fixed_id)

        self.assertEqual(
            {path.name: _sha256(path) for path in record.run_dir.iterdir()}, before
        )
        self.assertEqual(len(self._run_dirs()), 1)

    def test_invalid_run_id_is_rejected_before_writing(self) -> None:
        for bad_id in ("../escape", "short", "", "20261108T010203123456Z-ABCDEF01"):
            with self.subTest(run_id=bad_id):
                with self.assertRaises(ValueError):
                    self._create(run_id=bad_id)
        self.assertEqual(self._run_dirs(), [])


class ReproducibilityTest(_RunTestBase):
    """同参数必须同摘要；verify 必须能发现文件或参数被改动。"""

    def test_same_parameters_produce_identical_hashes(self) -> None:
        first = self._create(duration_ms=30.0)
        second = self._create(duration_ms=30.0)
        self.assertEqual(first.spec_sha256, second.spec_sha256)
        self.assertEqual(first.result_sha256, second.result_sha256)
        self.assertEqual(first.spike_count, second.spike_count)
        self.assertEqual(first.mean_rate_hz, second.mean_rate_hz)
        trace_a = self._load(first.trace_json)
        trace_b = self._load(second.trace_json)
        np.testing.assert_array_equal(trace_a["t_ms"], trace_b["t_ms"])
        np.testing.assert_array_equal(trace_a["v_mv"], trace_b["v_mv"])

    def test_default_run_verifies(self) -> None:
        record = self._create()
        report = lif_run.verify_lif_run(record.run_dir)
        self.assertTrue(report.ok, report.failed_checks)
        self.assertEqual(report.run_id, record.run_id)
        self.assertGreaterEqual(len(report.checks), 15)
        for name in (
            "spec_sha256_matches",
            "trace_file_sha256",
            "figure_file_sha256",
            "rerun_voltage_matches",
            "model_source_sha256_matches_current",
        ):
            self.assertIn(name, report.checks)
            self.assertTrue(report.checks[name], name)

    def test_verify_detects_tampered_trace(self) -> None:
        record = self._create(duration_ms=30.0)
        trace = self._load(record.trace_json)
        trace["v_mv"][5] += 0.001
        self._write(record.trace_json, trace)

        report = lif_run.verify_lif_run(record.run_dir)
        self.assertFalse(report.ok)
        for name in (
            "trace_file_sha256",
            "trace_result_sha256_matches",
            "rerun_voltage_matches",
        ):
            self.assertIn(name, report.failed_checks)

    def test_verify_detects_edited_parameters(self) -> None:
        record = self._create(duration_ms=30.0)
        document = self._load(record.run_json)
        document["model"]["parameters"]["tau_m_ms"] = 12.0
        self._write(record.run_json, document)

        report = lif_run.verify_lif_run(record.run_dir)
        self.assertFalse(report.ok)
        self.assertIn("spec_sha256_matches", report.failed_checks)
        self.assertIn("rerun_voltage_matches", report.failed_checks)

    def test_verify_detects_tampered_png(self) -> None:
        record = self._create(duration_ms=20.0)
        with record.figure_png.open("ab") as handle:
            handle.write(b"not-a-real-png-chunk")

        report = lif_run.verify_lif_run(record.run_dir)
        self.assertFalse(report.ok)
        self.assertIn("figure_file_sha256", report.failed_checks)
        self.assertTrue(report.checks["figure_dimensions_match"])

    def test_verify_reports_missing_trace_instead_of_crashing(self) -> None:
        record = self._create(duration_ms=20.0)
        record.trace_json.unlink()

        report = lif_run.verify_lif_run(record.run_dir)
        self.assertFalse(report.ok)
        self.assertIs(report.checks["trace_exists"], False)
        self.assertIn("trace_exists", report.failed_checks)

    def test_verify_rejects_missing_run_json(self) -> None:
        with self.assertRaises(FileNotFoundError):
            lif_run.verify_lif_run(self.runs_root / "does-not-exist")


class FailureCleanupTest(_RunTestBase):
    """任何一步失败都必须清理临时目录，不留下看似完整的运行。"""

    def test_png_failure_leaves_no_run_directory(self) -> None:
        with mock.patch.object(
            lif_run, "_write_figure_png", side_effect=RuntimeError("绘图失败")
        ):
            with self.assertRaises(RuntimeError):
                self._create(duration_ms=20.0)
        self.assertEqual(list(self.runs_root.iterdir()), [])

    def test_simulation_failure_leaves_no_run_directory(self) -> None:
        with self.assertRaises(ValueError):
            self._create(duration_ms=0.0)
        self.assertEqual(list(self.runs_root.iterdir()), [])

    def test_invalid_current_leaves_no_run_directory(self) -> None:
        with self.assertRaises(ValueError):
            self._create(current_na=np.array([0.5, 0.6]))
        self.assertEqual(list(self.runs_root.iterdir()), [])

    def test_non_identical_repeat_is_rejected_and_cleaned(self) -> None:
        real = simulate(LIFParams(), 0.5, duration_ms=20.0)
        calls: list[int] = []

        def fake_simulate(*args: object, **kwargs: object) -> LIFResult:
            calls.append(1)
            if len(calls) == 1:
                return real
            voltage = real.v_mv.copy()
            voltage[0] += 1e-9
            return LIFResult(
                params=real.params,
                t_ms=real.t_ms,
                v_mv=voltage,
                spike_times_ms=real.spike_times_ms,
                dt_ms=real.dt_ms,
            )

        with mock.patch.object(lif_run, "simulate", side_effect=fake_simulate):
            with self.assertRaises(RuntimeError):
                self._create(duration_ms=20.0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(list(self.runs_root.iterdir()), [])


class CliTest(_RunTestBase):
    """命令行入口应能完成一次运行并校验它。"""

    def test_cli_run_then_verify(self) -> None:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = lif_run.main(
                [
                    "run",
                    "--duration-ms",
                    "20",
                    "--runs-root",
                    str(self.runs_root),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("运行已保存", stdout.getvalue())
        run_dirs = self._run_dirs()
        self.assertEqual(len(run_dirs), 1)
        run_dir = run_dirs[0]

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = lif_run.main(["verify", str(run_dir)])
        self.assertEqual(code, 0)
        output = stdout.getvalue()
        self.assertIn("校验通过", output)
        self.assertIn("[OK] rerun_voltage_matches", output)

    def test_cli_verify_reports_failure_exit_code(self) -> None:
        record = self._create(duration_ms=20.0)
        with record.figure_png.open("ab") as handle:
            handle.write(b"tampered")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = lif_run.main(["verify", str(record.run_dir)])
        self.assertEqual(code, 1)
        self.assertIn("校验未通过", stdout.getvalue())

    def test_cli_reports_error_for_missing_run(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = lif_run.main(["verify", str(self.runs_root / "missing")])
        self.assertEqual(code, 1)
        self.assertIn("错误", stderr.getvalue())

    def test_cli_requires_a_subcommand(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as caught:
                lif_run.main([])
        self.assertEqual(caught.exception.code, 2)


class IsolationTest(unittest.TestCase):
    """实验层不得引入 Django，也不得重复实现 LIF 方程。"""

    def test_experiment_module_does_not_import_django(self) -> None:
        source = pathlib.Path(lif_run.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import django", source)
        self.assertNotIn("from django", source)
        self.assertNotIn("DJANGO_SETTINGS_MODULE", source)

    def test_default_runs_root_lives_under_data(self) -> None:
        self.assertEqual(lif_run.DEFAULT_RUNS_ROOT.name, "runs")
        self.assertEqual(lif_run.DEFAULT_RUNS_ROOT.parent.name, "data")


if __name__ == "__main__":
    unittest.main()
