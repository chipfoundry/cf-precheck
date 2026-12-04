"""Programmable ROM images: every instance needs its image in the project.

The rules match tapeout-tools/tapeout/ip_vault.py, which runs at transfer
time. A programmable leaf cell ``[Prefix_]CF_ROM_SYNC_core[__tag]`` takes its
image from ``rom/CF_ROM_SYNC[__tag].rom``; the tag is 1-16 lowercase letters or
digits. Image identity lives in the cell name, so a missing image and an
unused image are both errors here, as they are at transfer.

An IP's unused images are only reported when the design instantiates that IP,
because the transfer does not look at ``rom/`` for an IP it does not merge.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pya

# Programmable IP -> the leaf cell that carries its image. Add an entry when a
# new programmable ROM type is registered in the vault manifest.
PROGRAMMABLE_LEAVES = {
    "CF_ROM_SYNC": "CF_ROM_SYNC_core",
}

TAG = r"[a-z0-9]{1,16}"
_MAX_REPORTED = 20


def leaf_pattern(leaf: str) -> "re.Pattern[str]":
    """Match the leaf cell, with an optional prefix and an optional tag."""
    return re.compile(rf"^(?:[A-Za-z0-9]+_)*{re.escape(leaf)}(?:__({TAG}))?$")


def image_pattern(ip: str) -> "re.Pattern[str]":
    """Match an image file name for ``ip``: ``rom/<ip>[__tag].rom``."""
    return re.compile(rf"^rom/{re.escape(ip)}(?:__({TAG}))?\.rom$")


def image_name(ip: str, tag: str | None) -> str:
    return f"rom/{ip}{'__' + tag if tag else ''}.rom"


def required_images(cell_names, ip: str, leaf: str) -> dict[str, str]:
    """Images the design needs for ``ip``, as image -> the leaf cell that uses it."""
    pattern = leaf_pattern(leaf)
    needed: dict[str, str] = {}
    for name in sorted(cell_names):
        match = pattern.match(name)
        if match:
            needed.setdefault(image_name(ip, match.group(1)), name)
    return needed


def present_images(project: Path, ip: str) -> set[str]:
    """Image files for ``ip`` that exist under ``rom/``, relative to the project."""
    pattern = image_pattern(ip)
    found = set()
    rom_dir = project / "rom"
    if not rom_dir.is_dir():
        return found
    for path in rom_dir.iterdir():
        relative = path.relative_to(project).as_posix()
        if path.is_file() and pattern.match(relative):
            found.add(relative)
    return found


def cell_names_of(gds_path: Path) -> list[str]:
    layout = pya.Layout()
    layout.read(str(gds_path))
    return [cell.name for cell in layout.each_cell()]


def find_problems(project: Path, cell_names) -> tuple[list[str], list[str]]:
    """Return (missing, unused) for every programmable IP the design instantiates."""
    names = list(cell_names)
    missing: list[str] = []
    unused: list[str] = []
    for ip, leaf in sorted(PROGRAMMABLE_LEAVES.items()):
        needed = required_images(names, ip, leaf)
        if not needed:
            continue
        present = present_images(project, ip)
        missing.extend(
            f"{cell}: {image} is missing" for image, cell in sorted(needed.items()) if image not in present
        )
        unused.extend(f"{ip}: {image}" for image in sorted(present - set(needed)))
    return missing, unused


class RomImageCheck:
    __ref__ = "rom_image_check"
    __surname__ = "ROM Image"
    __supported_pdks__ = ["sky130A", "sky130B"]
    __supported_type__ = ["analog", "digital", "openframe", "mini", "double_wide"]
    __optional__ = False

    def __init__(self, precheck_config: dict, project_config: dict):
        self.precheck_config = precheck_config
        self.project_config = project_config
        self.project = Path(precheck_config["input_directory"])
        self.gds_input_file_path = self.project / f"gds/{project_config['user_module']}.gds"
        self.result = True
        self.details: str | None = None

    def run(self) -> bool:
        if not self.gds_input_file_path.exists():
            # The other checks already fail a missing GDS; do not fail it twice.
            logging.warning(f"{self.gds_input_file_path.name} not found; ROM image check skipped")
            return True

        missing, unused = find_problems(self.project, cell_names_of(self.gds_input_file_path))
        if not missing and not unused:
            logging.info("Every programmable ROM instance has its image")
            self.result = True
            return self.result

        parts = []
        if missing:
            parts.append(
                "Missing ROM image(s), the transfer cannot program these instances: "
                + ", ".join(missing[:_MAX_REPORTED])
            )
        if unused:
            parts.append(
                "ROM image(s) in rom/ that no instance uses. A tag was renamed or "
                "dropped in the layout: " + ", ".join(unused[:_MAX_REPORTED])
            )
        self.details = " ".join(parts)
        logging.error(self.details)
        self.result = False
        return self.result
