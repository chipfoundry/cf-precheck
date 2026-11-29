"""Double-wide openframe is a first-class precheck project type."""
from pathlib import Path

from cf_precheck.check_manager import ALL_CHECKS, build_sequence
from cf_precheck.config import get_project_config


def test_detects_double_wide_gds(tmp_path: Path):
    gds = tmp_path / "gds"
    gds.mkdir()
    (gds / "double_wide_openframe_project_wrapper.gds").write_bytes(b"gds")
    harness = tmp_path / "harness"

    cfg = get_project_config(tmp_path, harness)

    assert cfg["type"] == "double_wide"
    assert cfg["user_module"] == "double_wide_openframe_project_wrapper"
    assert cfg["golden_wrapper"] == "double_wide_openframe_project_wrapper_empty"
    assert cfg["top_module"] == "double_wide_chip_io"
    assert cfg["top_netlist"] == harness / "verilog/gl/double_wide_chip_io.v"
    assert cfg["user_netlist"] == tmp_path / "verilog/gl/double_wide_openframe_project_wrapper.v"


def test_double_wide_runs_padframe_checks_not_gpio_defines():
    sequence = build_sequence(ALL_CHECKS, "sky130A", "double_wide")
    assert "xor" in sequence
    assert "lvs" in sequence
    assert "oeb" in sequence
    assert "gpio_defines" not in sequence
    assert "topcell_check" in sequence
