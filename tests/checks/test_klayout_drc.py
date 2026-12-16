"""Tests for KLayout DRC thread count selection."""

import subprocess
from pathlib import Path

from cf_precheck.checks.klayout_drc import KlayoutBEOL, KlayoutFEOL, KlayoutOffgrid


def _make_configs(tmp_path: Path, pdk_name: str = "sky130A"):
    gds_dir = tmp_path / "input" / "gds"
    gds_dir.mkdir(parents=True)
    (gds_dir / "user_project_wrapper.gds").write_bytes(b"gds")

    out_dir = tmp_path / "output"
    (out_dir / "outputs" / "reports").mkdir(parents=True)
    (out_dir / "logs").mkdir(parents=True)

    precheck_config = {
        "input_directory": tmp_path / "input",
        "output_directory": out_dir,
        "pdk_path": Path(f"/pdk/{pdk_name}"),
    }
    project_config = {"user_module": "user_project_wrapper"}
    return precheck_config, project_config


def test_feol_runs_single_threaded(tmp_path, monkeypatch):
    precheck_config, project_config = _make_configs(tmp_path)
    captured = []

    def fake_run(cmd, stderr=None, stdout=None):
        captured.append(cmd)
        report_arg = next(a for a in cmd if str(a).startswith("report="))
        Path(report_arg.split("=", 1)[1]).write_text("<report-database></report-database>")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("cf_precheck.checks.klayout_drc.os.cpu_count", lambda: 16)
    monkeypatch.setattr("cf_precheck.checks.klayout_drc.subprocess.run", fake_run)

    check = KlayoutFEOL(precheck_config, project_config)
    assert check.run() is True
    assert len(captured) == 1
    assert "thr=1" in captured[0]
    assert "feol=true" in captured[0]


def test_beol_and_offgrid_use_cpu_count(tmp_path, monkeypatch):
    precheck_config, project_config = _make_configs(tmp_path)
    captured = []

    def fake_run(cmd, stderr=None, stdout=None):
        captured.append(cmd)
        report_arg = next(a for a in cmd if str(a).startswith("report="))
        Path(report_arg.split("=", 1)[1]).write_text("<report-database></report-database>")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("cf_precheck.checks.klayout_drc.os.cpu_count", lambda: 16)
    monkeypatch.setattr("cf_precheck.checks.klayout_drc.subprocess.run", fake_run)

    assert KlayoutBEOL(precheck_config, project_config).run() is True
    assert KlayoutOffgrid(precheck_config, project_config).run() is True
    assert len(captured) == 2
    assert "thr=16" in captured[0]
    assert "beol=true" in captured[0]
    assert "thr=16" in captured[1]
    assert "offgrid=true" in captured[1]
