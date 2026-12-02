"""Regression: uncompress_gds must surface real make failures, not swallow them.

The previous implementation captured stderr/stdout into PIPE and threw them
away, used ``subprocess.run`` without ``check=True`` (so its
``except CalledProcessError`` block was dead code), and returned silently on
ANY make failure. That meant Fargate-only failures (e.g. disk pressure during
gunzip on a heavy repo) bubbled up as the misleading downstream error
"A single valid GDS was not found" with no information about why. See
chipfoundry/cf-cli#20.
"""

from __future__ import annotations

import gzip
import logging
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from cf_precheck.config import uncompress_gds


def _completed(returncode: int, stderr: bytes = b"", stdout: bytes = b"") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(
        args="make ... uncompress",
        returncode=returncode,
        stderr=stderr,
        stdout=stdout,
    )


def test_success_when_gds_files_present_regardless_of_exit_code(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Caravel-lite Makefile legitimately exits 2 on the mag/ step after the
    gds/ step succeeds. As long as gds/*.gds is on disk, treat as success."""
    (tmp_path / "gds").mkdir()
    (tmp_path / "gds" / "user_project_wrapper.gds").write_bytes(b"GDSII")
    (tmp_path / "gds" / "other.gds").write_bytes(b"GDSII")

    with patch.object(
        subprocess, "run",
        return_value=_completed(2, stderr=b"gzip: mag/user_project_wrapper.mag already exists"),
    ), caplog.at_level(logging.INFO):
        uncompress_gds(tmp_path, Path("/opt/caravel"))

    info_msgs = [r.message for r in caplog.records if r.levelno == logging.INFO]
    assert any("produced 2 gds/*.gds file" in m for m in info_msgs), info_msgs
    assert any("user_project_wrapper.gds" in m for m in info_msgs), info_msgs
    assert any("other.gds" in m for m in info_msgs), info_msgs
    assert any("make exit 2" in m for m in info_msgs), info_msgs


def test_critical_with_stderr_when_make_fails_and_no_gds(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Real make failure (e.g. disk full, missing tool) on a repo with no
    pre-existing gds/*.gds — surface stderr + returncode, then exit 252."""
    (tmp_path / "gds").mkdir()
    stderr = b"gunzip: write error: No space left on device\n"

    with patch.object(
        subprocess, "run", return_value=_completed(2, stderr=stderr),
    ), caplog.at_level(logging.CRITICAL):
        with pytest.raises(SystemExit) as excinfo:
            uncompress_gds(tmp_path, Path("/opt/caravel"))

    assert excinfo.value.code == 252
    crit_msgs = [r.message for r in caplog.records if r.levelno == logging.CRITICAL]
    assert any("make uncompress failed" in m for m in crit_msgs), crit_msgs
    assert any("No space left on device" in m for m in crit_msgs), crit_msgs
    assert any("exit 2" in m for m in crit_msgs), crit_msgs


def test_critical_when_make_succeeds_but_no_gds_produced(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """make exits 0 (e.g. no .gds.gz inputs to operate on) but no .gds files
    appear: cf-precheck cannot proceed; surface a clear "produced no gds"
    message instead of the misleading downstream "no valid GDS" error."""
    (tmp_path / "gds").mkdir()

    with patch.object(
        subprocess, "run", return_value=_completed(0, stdout=b"Nothing to do for 'uncompress'."),
    ), caplog.at_level(logging.CRITICAL):
        with pytest.raises(SystemExit) as excinfo:
            uncompress_gds(tmp_path, Path("/opt/caravel"))

    assert excinfo.value.code == 252
    crit_msgs = [r.message for r in caplog.records if r.levelno == logging.CRITICAL]
    assert any("reported success" in m for m in crit_msgs), crit_msgs
    assert any("produced no" in m for m in crit_msgs), crit_msgs


def test_missing_gds_dir_treated_as_no_gds(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """If gds/ doesn't exist at all (malformed repo), still surface a clear
    error rather than silently passing or KeyError'ing later."""
    with patch.object(
        subprocess, "run",
        return_value=_completed(0, stdout=b"make: *** No rule to make target 'uncompress'."),
    ), caplog.at_level(logging.CRITICAL):
        with pytest.raises(SystemExit) as excinfo:
            uncompress_gds(tmp_path, Path("/opt/caravel"))

    assert excinfo.value.code == 252


def _make_expands(gz_bytes: bytes, out_name: str):
    """Side effect for subprocess.run that mimics `make uncompress` writing gds/<out_name>."""
    def _run(*args, **kwargs):
        cwd = Path(kwargs["cwd"])
        (cwd / "gds" / out_name).write_bytes(gzip.decompress(gz_bytes))
        return _completed(0, stdout=b"")
    return _run


def test_expanded_archive_is_removed_after_uncompress(tmp_path: Path) -> None:
    """make expands gds/wrapper.gds.gz -> gds/wrapper.gds; the archive must go so
    run_precheck sees exactly one GDS for the module."""
    (tmp_path / "gds").mkdir()
    payload = b"GDSII-WRAPPER-PAYLOAD" * 100
    (tmp_path / "gds" / "wrapper.gds.gz").write_bytes(gzip.compress(payload))

    with patch.object(subprocess, "run", side_effect=_make_expands(gzip.compress(payload), "wrapper.gds")):
        uncompress_gds(tmp_path, Path("/opt/caravel"))

    assert (tmp_path / "gds" / "wrapper.gds").read_bytes() == payload
    assert not (tmp_path / "gds" / "wrapper.gds.gz").exists()


def test_committed_pair_keeps_archive_so_run_precheck_refuses(tmp_path: Path) -> None:
    """If both forms were committed before the run, do not delete either here;
    run_precheck's explicit 'Both compressed and uncompressed GDS exist' check owns that."""
    (tmp_path / "gds").mkdir()
    (tmp_path / "gds" / "wrapper.gds").write_bytes(b"GDSII")
    (tmp_path / "gds" / "wrapper.gds.gz").write_bytes(gzip.compress(b"GDSII"))

    with patch.object(subprocess, "run", return_value=_completed(0)):
        uncompress_gds(tmp_path, Path("/opt/caravel"))

    assert (tmp_path / "gds" / "wrapper.gds.gz").exists()


def test_mismatched_expansion_keeps_archive_and_exits(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A partial or wrong expansion must never cost us the archive."""
    (tmp_path / "gds").mkdir()
    (tmp_path / "gds" / "wrapper.gds.gz").write_bytes(gzip.compress(b"FULL-CONTENT"))

    def _partial(*args, **kwargs):
        (Path(kwargs["cwd"]) / "gds" / "wrapper.gds").write_bytes(b"FULL-CON")
        return _completed(0)

    with patch.object(subprocess, "run", side_effect=_partial), caplog.at_level(logging.CRITICAL):
        with pytest.raises(SystemExit) as excinfo:
            uncompress_gds(tmp_path, Path("/opt/caravel"))

    assert excinfo.value.code == 252
    assert (tmp_path / "gds" / "wrapper.gds.gz").exists()
    assert any("refusing to delete the archive" in r.message for r in caplog.records)
