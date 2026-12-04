"""OpenRAM SRAM detection."""

from __future__ import annotations

import pytest

pya = pytest.importorskip("pya")

from cf_precheck.check_manager import ALL_CHECKS, build_sequence
from cf_precheck.checks.openram_sram import OpenramSramCheck, is_openram_cell


def _write_gds(path, child_names):
    layout = pya.Layout()
    top = layout.create_cell("user_project_wrapper")
    layer = layout.layer(68, 20)
    for name in child_names:
        child = layout.create_cell(name)
        child.shapes(layer).insert(pya.Box(0, 0, 1000, 1000))
        top.insert(pya.CellInstArray(child.cell_index(), pya.Trans()))
    path.parent.mkdir(parents=True, exist_ok=True)
    layout.write(str(path))


def _check(tmp_path, child_names):
    project = tmp_path / "project"
    _write_gds(project / "gds" / "user_project_wrapper.gds", child_names)
    return OpenramSramCheck({"input_directory": project}, {"user_module": "user_project_wrapper"})


@pytest.mark.parametrize("name,expected", [
    ("sky130_sram_2kbyte_1rw1r_32x512_8", True),
    ("sky130_sram_1kbyte_1rw1r_32x256_8_bitcell_array", True),
    ("sky130_fd_bd_sram__openram_dp_cell", True),
    ("sky130_fd_bd_sram__openram_sp_cell_opt1", True),
    ("sky130_fd_bd_sram__openram_sp_cell_opt1_replica_ce", False),
    ("sky130_fd_bd_sram__openram_sp_cell_opt1_replica_cell", False),
    ("sky130_fd_bd_sram__openram_sp_cell_opt1a_cell", False),
    ("sky130_fd_bd_sram__openram_sp_cell_opt1a_replica_ce", False),
    ("sky130_fd_bd_sram__sram_sp_cell_opt1", False),
    ("CF_SRAM_1024x32", False),
    ("sky130_fd_sc_hd__dfxtp_1", False),
])
def test_is_openram_cell(name, expected):
    assert is_openram_cell(name) is expected


def test_fails_on_openram_macro(tmp_path, caplog):
    check = _check(tmp_path, ["sky130_sram_2kbyte_1rw1r_32x512_8", "sky130_fd_sc_hd__inv_2"])
    assert check.run() is False
    assert "sky130_sram_2kbyte_1rw1r_32x512_8" in check.details
    assert "no longer accepted" in caplog.text


def test_sram22_replica_cells_are_not_openram(tmp_path):
    # SRAM22 storage bitcells plus the replica cells it reuses from the OpenRAM bitcell set.
    check = _check(tmp_path, [
        "sky130_fd_bd_sram__sram_sp_cell_opt1",
        "sky130_fd_bd_sram__openram_sp_cell_opt1_replica_ce",
        "sky130_fd_bd_sram__openram_sp_cell_opt1_replica_cell",
        "sky130_fd_bd_sram__openram_sp_cell_opt1a_cell",
        "sky130_fd_bd_sram__openram_sp_cell_opt1a_replica_ce",
    ])
    assert check.run() is True
    assert check.details is None


def test_openram_storage_cell_still_fails_alongside_replica_cells(tmp_path, caplog):
    check = _check(tmp_path, [
        "sky130_fd_bd_sram__openram_sp_cell_opt1_replica_ce",
        "sky130_fd_bd_sram__openram_sp_cell_opt1",
    ])
    assert check.run() is False
    assert "sky130_fd_bd_sram__openram_sp_cell_opt1" in check.details
    assert "replica_ce" not in check.details


def test_passes_without_openram(tmp_path):
    check = _check(tmp_path, ["CF_SRAM_1024x32", "sky130_fd_sc_hd__inv_2"])
    assert check.run() is True
    assert check.details is None


def test_registered_for_sky130_only():
    assert OpenramSramCheck.__ref__ in build_sequence(ALL_CHECKS, "sky130A", "digital")
    assert OpenramSramCheck.__ref__ not in build_sequence(ALL_CHECKS, "gf180mcuD", "digital")
