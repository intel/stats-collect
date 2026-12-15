# vim: ts=4 sw=4 tw=100 et ai si
#
# Copyright (C) 2025-2026 Intel Corporation
# SPDX-License-Identifier: BSD-3-Clause
#
# Author: Artem Bityutskiy <artem.bityutskiy@linux.intel.com>

"""Tests for the 'InterruptsParser' module."""

from __future__ import annotations

import typing
from types import MappingProxyType

import pytest
from pepclibs.helperlibs import Trivial
from pepclibs.helperlibs.Exceptions import Error, ErrorBadFormat

from statscollectlibs.parsers import InterruptsParser
from tests import _Common

if typing.TYPE_CHECKING:
    from pathlib import Path
    from typing import Final, TypedDict

    class _GoodInputEntry(TypedDict):
        yield_cnt: int
        input: str

_TEST_FILES_DIR: Final = _Common.get_test_data_base() / "test_module_InterruptsParser" / "files"

def test_cut_files():
    """
    Test that 'InterruptsParser' handles files from '_TEST_FILES_DIR' with the last
    '/proc/interrupts' snapshot cut.
    """

    def _do_asserts(first_snapshot, last_snapshot):
        """
        Compare the first and last '/proc/interrupts' snapshots, ensure they are valid and the
        same number of CPUs and IRQs are present.
        """

        assert "timestamp" in first_snapshot, f"{pfx}: Missing 'timestamp' in first snapshot"
        assert "timestamp" in last_snapshot, f"{pfx}: Missing 'timestamp' in last snapshot"

        assert first_snapshot["timestamp"] < last_snapshot["timestamp"], \
               f"{pfx}: Expected increasing timestamps, but got '{first_snapshot['timestamp']}'"\
               f" followed by '{last_snapshot['timestamp']}'"

        assert "cpu2irqs" in first_snapshot, f"{pfx}: Missing 'cpu2irqs' in first snapshot"
        assert "cpu2irqs" in last_snapshot, f"{pfx}: Missing 'cpu2irqs' in last snapshot"

        assert len(first_snapshot["cpu2irqs"]) == len(last_snapshot["cpu2irqs"]), \
               f"{pfx}: Expected the same number of CPUs, but got " \
               f"{Trivial.rangify(list(first_snapshot['cpu2irqs']))} and " \
               f"{Trivial.rangify(list(last_snapshot['cpu2irqs']))}"

        assert len(first_snapshot["irq_info"]) == len(last_snapshot["irq_info"]), \
               f"{pfx}: Expected the same number of IRQs, but got " \
               f"{list(first_snapshot['irq_info'])} and {list(last_snapshot['irq_info'])}"

    for test_file in _TEST_FILES_DIR.iterdir():
        if "-cut" not in test_file.name:
            continue

        pfx = str(test_file)
        parser = InterruptsParser.InterruptsParser(path=test_file)
        generator = parser.next()

        first_snapshot = next(generator)
        last_snapshot = None
        for last_snapshot in generator:
            pass

        assert last_snapshot is not None, \
               f"{pfx}: Expected multiple '/proc/interrupts' snapshots, but got only one"

        _do_asserts(first_snapshot, last_snapshot)

        first_snapshot, last_snapshot = parser.get_first_and_last()

        _do_asserts(first_snapshot, last_snapshot)

def test_complete_files():
    """
    Test that 'InterruptsParser' handles files from '_TEST_FILES_DIR' with complete
    '/proc/interrupts' snapshots.
    """

    for test_file in _TEST_FILES_DIR.iterdir():
        if "-cut" in test_file.name:
            continue

        parser = InterruptsParser.InterruptsParser(path=test_file)
        first_snapshot = last_snapshot = None
        for data_set in parser.next():
            if first_snapshot is None:
                first_snapshot = data_set
            last_snapshot = data_set

            assert "timestamp" in data_set
            assert "cpu2irqs" in data_set
            assert "irq_info" in data_set

            assert data_set["timestamp"] > 0
            assert data_set["cpu2irqs"]
            assert data_set["irq_info"]

            for cpu, cpu_irqs in data_set["cpu2irqs"].items():
                assert cpu >= 0, f"Negative CPU number '{cpu}'"
                for irqname, cnt in cpu_irqs.items():
                    assert cnt >= 0, \
                           f"Negative interrupts count '{cnt}' for '{irqname}' on CPU '{cpu}'"

            for name, info in data_set["irq_info"].items():
                assert "irq_num" in info, f"Missing 'irq_num' for '{name}'"
                assert "chip_name" in info, f"Missing 'chip_name' for '{name}'"
                assert "hwirq" in info, f"Missing 'hwirq' for '{name}'"
                assert "action" in info, f"Missing 'action' for '{name}'"
                assert "descr" in info, f"Missing 'descr' for '{name}'"

        first_and_last = parser.get_first_and_last()
        assert first_and_last == (first_snapshot, last_snapshot), \
               f"{test_file}: 'get_first_and_last()' returned other snapshots than the first and " \
               f"last ones 'next()' yielded"

# A '/proc/interrupts' snapshot, as read from the file.
_SNAPSHOT: Final = """\
           CPU0       CPU1
 12:        144          7   IO-APIC  12-edge      i8042, ehci_hcd:usb1
 25:       4210       3971  PCI-MSIX-0000:00:02.0   1-edge      virtio1-req.0
 26:          0          0  PCI-MSIX-0000:00:03.0   0-edge
NMI:          0          0   Non-maskable interrupts
LOC:      52011      48734   Local timer interrupts
TLB:        120        233   TLB shootdowns
ERR:          3
"""

def test_snapshot():
    """
    Test that 'parse_snapshot()' parses the per-CPU counts and the IRQ information of a
    '/proc/interrupts' snapshot.
    """

    dataset = InterruptsParser.parse_snapshot(_SNAPSHOT)
    assert "timestamp" not in dataset, f"Unexpected 'timestamp' in the dataset: {dataset}"

    cpu2irqs = {0: {"IRQ12": 144, "IRQ25": 4210, "IRQ26": 0, "NMI": 0, "LOC": 52011,
                    "TLB": 120, "ERR": 3},
                1: {"IRQ12": 7, "IRQ25": 3971, "IRQ26": 0, "NMI": 0, "LOC": 48734,
                    "TLB": 233, "ERR": 3}}
    assert dataset["cpu2irqs"] == cpu2irqs, f"Bad 'cpu2irqs': {dataset['cpu2irqs']}"

    special: dict[str, str | None] = {"chip_name": None, "hwirq": None, "action": None}
    irq_info = {
        "IRQ12": {"irq_num": "12", "chip_name": "IO-APIC", "hwirq": "12-edge",
                  "action": "i8042, ehci_hcd:usb1", "descr": None},
        "IRQ25": {"irq_num": "25", "chip_name": "PCI-MSIX-0000:00:02.0", "hwirq": "1-edge",
                  "action": "virtio1-req.0", "descr": None},
        "IRQ26": {"irq_num": "26", "chip_name": "PCI-MSIX-0000:00:03.0", "hwirq": "0-edge",
                  "action": None, "descr": None},
        "NMI": {"irq_num": "NMI", **special, "descr": "Non-maskable interrupts"},
        "LOC": {"irq_num": "LOC", **special, "descr": "Local timer interrupts"},
        "TLB": {"irq_num": "TLB", **special, "descr": "TLB shootdowns"},
        "ERR": {"irq_num": "ERR", **special, "descr": None},
    }
    assert dataset["irq_info"] == irq_info, f"Bad 'irq_info': {dataset['irq_info']}"

def test_snapshot_bad_input():
    """Test that 'parse_snapshot()' fails with input that is not a single snapshot."""

    bad_inputs = (("", "found 0"),
                  (f"Timestamp: 1234567890.1\n{_SNAPSHOT}", "Unexpected timestamp line"),
                  (f"{_SNAPSHOT}{_SNAPSHOT}", "found 2"),
                  ("CPU0 CPU1\n 25:  4210", "Expected 2 counts for 'IRQ25', got 1"),
                  ("CPU0 CPU1 CPU2\nLOC:  5  6", "Expected 3 counts for 'LOC', got 2"))
    for bad_input, match in bad_inputs:
        with pytest.raises(ErrorBadFormat, match=match):
            InterruptsParser.parse_snapshot(bad_input)

_BAD_INPUT: Final = MappingProxyType({
    "Too short input #1": "Timestamp: 1234567890.1",

    "Too short input #2": "Timestamp: 1234567890.1\nCPU1 CPU2",

    "Too short input #3": """Timestamp: 1234567890.1
CPU1 CPU2
Interrupted, exiting""",

    "Too short input #4": "",

    "Too short input #5": "  # comment",

    "Bad timestamp": r"""Timestamp: K1
CPU1 CPU2
1: 1 1""",

    "Bad CPU number": r"""Timestamp: 1234567890.1
CPU-1 CPU2
1: x""",

    "Bad interrupts count value": r"""Timestamp: 1234567890.1
CPU1 CPU2
1: x""",

    "No interrupt counts": r"""Timestamp: 1234567890.1
CPU1 CPU2
LOC:""",

    "Bad header element": r"""Timestamp: 1234567890.1
CPU1 XPU2
1: 1 1""",

    "Empty header": r"""Timestamp: 1234567890.1

1: 1 1""",
})

def test_bad_input():
    """
    Test that 'InterruptsParser' fails with invalid input.
    """

    for name, bad_input in _BAD_INPUT.items():
        parser = InterruptsParser.InterruptsParser(lines=iter(bad_input.splitlines()))
        try:
            for _ in parser.next():
                pass
        except ErrorBadFormat:
            continue

        assert False, f"Did not get 'ErrorBadFormat' with the following bad input: '{name}'"

_GOOD_INPUT: Final[MappingProxyType[str, _GoodInputEntry]] = MappingProxyType({
    "Good input #1": {
        "yield_cnt": 1,
        "input": r"""Timestamp: 1234567890.1
CPU1 CPU2
1: 1 3""",
    },

    "Good input #2": {
        "yield_cnt": 1,
        "input": r"""Timestamp: 1234567890.1
CPU1 CPU2
1: 1 3
Timestamp: 1234567890.2""",
    },

    "Good input #3": {
        "yield_cnt": 1,
        "input": r"""Timestamp: 1234567890.1
CPU1 CPU2
1: 1 3
Timestamp: 1234567890.2
CPU1 CPU2""",
    },

    "Good input #4": {
        "yield_cnt": 1,
        "input": r"""Timestamp: 1234567890.1
CPU1 CPU2
1: 1 3
Timestamp: 1234567890.2
CPU1 CPU2
Interrupted, exiting""",
    },

    "Good input #5": {
        "yield_cnt": 2,
        "input": r"""Timestamp: 1234567890.1
CPU1
1: 1
Timestamp: 1234567890.2
CPU1
1: 2
Interrupted, exiting""",
    },

    "Good input #6": {
        "yield_cnt": 1,
        "input": r"""Timestamp: 1234567890.1
CPU1 CPU2
# A comment.
1: 1 3""",
    },

    "Good input #7": {
        "yield_cnt": 1,
        "input": r"""Timestamp: 0.0
CPU1 CPU2
1: 1 3""",
    },
})

def test_good_input():
    """
    Test that 'InterruptsParser' handles valid input.
    """

    for name, good_input in _GOOD_INPUT.items():
        parser = InterruptsParser.InterruptsParser(lines=iter(good_input["input"].splitlines()))
        cnt = 0
        try:
            for _ in parser.next():
                cnt += 1
        except ErrorBadFormat:
            assert False, f"Got 'ErrorBadFormat' with the following good input: '{name}'"

        assert cnt == good_input["yield_cnt"], \
               f"Did not get the expected number of yields with good input: '{name}'"

def test_bad_init_args():
    """Test that 'InterruptsParser' fails with bad constructor arguments."""

    path = _TEST_FILES_DIR / "rpl0-interrupts.raw.txt"

    with pytest.raises(Error, match="but not both"):
        InterruptsParser.InterruptsParser(path=path, lines=iter(["Timestamp: 1.0"]))

    with pytest.raises(Error, match="Please specify either 'path' or 'lines'$"):
        InterruptsParser.InterruptsParser()

    with pytest.raises(Error, match="Please provide a Path object"):
        InterruptsParser.InterruptsParser(path=str(path))  # type: ignore[arg-type]

def test_missing_file(tmp_path: Path):
    """Test that 'InterruptsParser' fails with a missing input file."""

    parser = InterruptsParser.InterruptsParser(path=tmp_path / "missing.raw.txt")

    with pytest.raises(Error, match="Failed to open"):
        for _ in parser.next():
            pass

    with pytest.raises(Error, match="Failed to open"):
        parser.get_first_and_last()

def test_first_and_last_lines():
    """Test that 'get_first_and_last()' fails when the parser reads lines, not a file."""

    parser = InterruptsParser.InterruptsParser(lines=iter(["Timestamp: 1.0"]))

    with pytest.raises(Error, match="Cannot get first and last snapshots from an iterator"):
        parser.get_first_and_last()

# TODO: Remove this test in 2027 when old 'timestamp:' format support is dropped.
def test_old_timestamp_format():
    """
    Test that 'InterruptsParser' accepts the old lowercase 'timestamp:' format.
    """

    old_format_input = """timestamp: 1234567890.1
CPU1 CPU2
1: 1 3
timestamp: 1234567890.2
CPU1 CPU2
1: 2 4
Interrupted, exiting"""

    parser = InterruptsParser.InterruptsParser(lines=iter(old_format_input.splitlines()))
    cnt = 0
    try:
        for _ in parser.next():
            cnt += 1
    except ErrorBadFormat:
        assert False, "Got 'ErrorBadFormat' with old-format 'timestamp:' input"

    assert cnt == 2, f"Expected 2 datasets from old-format input, got {cnt}"
