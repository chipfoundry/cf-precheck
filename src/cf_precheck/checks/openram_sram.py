import logging
import re
from pathlib import Path

import pya

# OpenRAM-generated sky130 macros are named sky130_sram_<size>_<ports>_<w>x<d>_<n>
# (e.g. sky130_sram_2kbyte_1rw1r_32x512_8) and are built from the OpenRAM
# bitcell set (sky130_fd_bd_sram__openram_*). Any cell matching either
# pattern means an OpenRAM SRAM is in the design.
OPENRAM_CELL_PATTERNS = [
    re.compile(r"^sky130_sram_", re.IGNORECASE),
    re.compile(r"openram", re.IGNORECASE),
]

# SRAM22 (sky130_fd_bd_sram) macros reuse four OpenRAM-named cells as replica
# columns: two replica wrappers and the bitcells they instantiate. They hold no
# storage array, so they are not an OpenRAM SRAM. Names are exact matches; any
# other openram-named cell (including storage bitcells) is still flagged.
OPENRAM_REPLICA_CELL_EXEMPTIONS = frozenset({
    "sky130_fd_bd_sram__openram_sp_cell_opt1_replica_ce",
    "sky130_fd_bd_sram__openram_sp_cell_opt1_replica_cell",
    "sky130_fd_bd_sram__openram_sp_cell_opt1a_cell",
    "sky130_fd_bd_sram__openram_sp_cell_opt1a_replica_ce",
})

_MAX_REPORTED_CELLS = 20


def is_openram_cell(name: str) -> bool:
    if name in OPENRAM_REPLICA_CELL_EXEMPTIONS:
        return False
    return any(p.search(name) for p in OPENRAM_CELL_PATTERNS)


def find_openram_cells(gds_input_file_path: Path) -> list[str]:
    layout = pya.Layout()
    layout.read(str(gds_input_file_path))
    return sorted(cell.name for cell in layout.each_cell() if is_openram_cell(cell.name))


class OpenramSramCheck:
    __ref__ = "openram_sram_check"
    __surname__ = "OpenRAM SRAM"
    __supported_pdks__ = ["sky130A", "sky130B"]
    __supported_type__ = ["analog", "digital", "openframe", "mini", "double_wide"]
    __optional__ = False

    def __init__(self, precheck_config: dict, project_config: dict):
        self.precheck_config = precheck_config
        self.project_config = project_config
        self.gds_input_file_path = precheck_config["input_directory"] / f"gds/{project_config['user_module']}.gds"
        self.result = True
        self.details: str | None = None

    def run(self) -> bool:
        if not self.gds_input_file_path.exists():
            logging.warning(f"{self.gds_input_file_path.name} not found")
            return False

        cells = find_openram_cells(self.gds_input_file_path)
        if not cells:
            logging.info("No OpenRAM SRAM cells found")
            self.result = True
            return self.result

        # Report the macros themselves first; their internal cells are noise.
        macros = [c for c in cells if c.lower().startswith("sky130_sram_")]
        macros = [m for m in macros if not any(m != o and m.startswith(o + "_") for o in macros)]
        shown = macros or cells
        listed = ", ".join(shown[:_MAX_REPORTED_CELLS])
        if len(shown) > _MAX_REPORTED_CELLS:
            listed += f", ... ({len(shown) - _MAX_REPORTED_CELLS} more)"
        self.details = (
            f"OpenRAM SRAM macros are no longer accepted for tapeout. "
            f"Found {len(cells)} OpenRAM cell(s) in {self.gds_input_file_path.name}: {listed}. "
            f"Remove the OpenRAM SRAM from the design."
        )
        logging.error(self.details)
        self.result = False
        return self.result
