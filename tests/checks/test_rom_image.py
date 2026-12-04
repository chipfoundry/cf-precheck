"""Programmable ROM image presence, matching the transfer-time rules."""

from __future__ import annotations

import pytest

pya = pytest.importorskip("pya")

from cf_precheck.check_manager import ALL_CHECKS, build_sequence
from cf_precheck.checks.rom_image import (
    RomImageCheck,
    find_problems,
    leaf_pattern,
    required_images,
)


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


def _project(tmp_path, leaves, images=()):
    project = tmp_path / "project"
    _write_gds(project / "gds" / "user_project_wrapper.gds", list(leaves))
    for image in images:
        target = project / image
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("00\n")
    return project


def _check(project):
    return RomImageCheck({"input_directory": project}, {"user_module": "user_project_wrapper"})


@pytest.mark.parametrize(
    "name,tag",
    [
        ("CF_ROM_SYNC_core", None),
        ("CF_ROM_SYNC_core__boot", "boot"),
        ("Top_CF_ROM_SYNC_core__data1", "data1"),
    ],
)
def test_leaf_names_resolve_to_their_tag(name, tag):
    assert leaf_pattern("CF_ROM_SYNC_core").match(name).group(1) == tag


@pytest.mark.parametrize(
    "name",
    [
        "CF_ROM_SYNC_core$1",
        "CF_ROM_SYNC_core_boot",
        "CF_ROM_SYNC_core__Boot",
        "CF_ROM_SYNC_core__",
        "CF_ROM_SYNC_core__" + "a" * 17,
        "CF_ROM_SYNC",
    ],
)
def test_unrecognized_names_are_not_leaves(name):
    assert leaf_pattern("CF_ROM_SYNC_core").match(name) is None


def test_required_images_follow_the_tags():
    names = ["CF_ROM_SYNC_core", "CF_ROM_SYNC_core__boot", "CF_ROM_SYNC__boot", "CF_ROM_SYNC"]
    assert required_images(names, "CF_ROM_SYNC", "CF_ROM_SYNC_core") == {
        "rom/CF_ROM_SYNC.rom": "CF_ROM_SYNC_core",
        "rom/CF_ROM_SYNC__boot.rom": "CF_ROM_SYNC_core__boot",
    }


def test_passes_when_every_instance_has_its_image(tmp_path):
    project = _project(
        tmp_path,
        ["CF_ROM_SYNC_core", "CF_ROM_SYNC_core__boot", "CF_ROM_SYNC__boot"],
        ["rom/CF_ROM_SYNC.rom", "rom/CF_ROM_SYNC__boot.rom"],
    )
    check = _check(project)
    assert check.run() is True
    assert check.details is None


def test_fails_on_a_tagged_instance_without_its_image(tmp_path):
    project = _project(tmp_path, ["CF_ROM_SYNC_core__boot"], ["rom/CF_ROM_SYNC.rom"])
    check = _check(project)
    assert check.run() is False
    assert "CF_ROM_SYNC_core__boot: rom/CF_ROM_SYNC__boot.rom is missing" in check.details


def test_fails_on_an_untagged_instance_without_its_image(tmp_path):
    project = _project(tmp_path, ["CF_ROM_SYNC_core"])
    check = _check(project)
    assert check.run() is False
    assert "rom/CF_ROM_SYNC.rom is missing" in check.details


def test_fails_on_an_image_no_instance_uses(tmp_path):
    project = _project(
        tmp_path,
        ["CF_ROM_SYNC_core__boot"],
        ["rom/CF_ROM_SYNC__boot.rom", "rom/CF_ROM_SYNC__oldname.rom"],
    )
    check = _check(project)
    assert check.run() is False
    assert "rom/CF_ROM_SYNC__oldname.rom" in check.details
    assert "no instance uses" in check.details


def test_stray_image_passes_when_the_ip_is_not_in_the_design(tmp_path):
    # The transfer only looks at rom/ for IPs it merges, so an unused file
    # for an absent IP is not an error.
    project = _project(tmp_path, ["Unrelated_cell"], ["rom/CF_ROM_SYNC__old.rom"])
    assert find_problems(project, ["Unrelated_cell"]) == ([], [])
    assert _check(project).run() is True


def test_two_rom_kinds_are_checked_separately(tmp_path):
    # CF_ROM__a.rom must not satisfy or be counted against CF_ROM_SYNC.
    project = _project(
        tmp_path,
        ["CF_ROM_SYNC_core__a", "CF_ROM_core__a"],
        ["rom/CF_ROM_SYNC__a.rom", "rom/CF_ROM__a.rom"],
    )
    assert find_problems(project, ["CF_ROM_SYNC_core__a", "CF_ROM_core__a"]) == ([], [])
    check = _check(project)
    assert check.run() is True


def test_a_missing_gds_is_left_to_the_other_checks(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    check = _check(project)
    assert check.run() is True


def test_registered_in_the_sequence():
    assert "rom_image_check" in ALL_CHECKS
    sequence = build_sequence(ALL_CHECKS, "sky130A", "digital")
    assert "rom_image_check" in sequence
