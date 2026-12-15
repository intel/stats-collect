# vim: ts=4 sw=4 tw=100 et ai si
#
# Copyright (C) 2025 Intel Corporation
# SPDX-License-Identifier: BSD-3-Clause
#
# Author: Artem Bityutskiy <artem.bityutskiy@linux.intel.com>

"""
Parse raw interrupts statistics, which may contain multiple snapshots of the "/proc/interrupts" file
contents separated by "Timestamp: <time_since_epoch>" lines.

Public classes overview.

    - 'InterruptsParser' - parser for raw interrupts statistics.

Public functions overview.

    - 'parse_snapshot()' - parse a single '/proc/interrupts' snapshot.

Public types overview.

    - 'IRQInfoTypedDict' - the IRQ information dictionary type.
    - 'DataSetTypedDict' - the data set dictionary type yielded by the 'InterruptsParser' parser.
"""

from __future__ import annotations  # Remove when switching to Python 3.10+.

import itertools
import os
import re
import typing
from pathlib import Path

from pepclibs.helperlibs import Trivial
from pepclibs.helperlibs.Exceptions import Error, ErrorBadFormat

if typing.TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from typing import IO, Final, Literal, TypedDict, cast

    class IRQInfoTypedDict(TypedDict, total=False):
        """
        The IRQ information dictionary type.

        Attributes:
            irq_num: The interrupt number or special name, such as "NMI".
            chip_name: The interrupt chip name. 'None' for special names.
            hwirq: The platform-specific HW interrupt information, on x86 it is the HW interrupt
                   number and type. 'None' for special names.
            action: The comma-separated interrupt handler names, such as "i8042, ehci_hcd:usb1".
                    'None' for special names and for interrupts without handlers.
            descr: The special name description, such as "Local timer interrupts" for "LOC".
                   'None' for interrupt numbers and for special names without a description,
                   such as "ERR".
        """

        irq_num: str
        chip_name: str | None
        hwirq: str | None
        action: str | None
        descr: str | None

    class DataSetTypedDict(TypedDict, total=False):
        """
        The data set dictionary type yielded by the 'InterruptsParser' parser.

        Attributes:
            timestamp: Time since epoch when the '/proc/interrupts' snapshot was taken.
            cpu2irqs: A dictionary indexed by CPU numbers, where the values are dictionaries indexed
                      by IRQ names with the interrupt counts as values.
            irq_info: A dictionary indexed by IRQ names, where the values are dictionaries of type
                      'IRQInfoTypedDict'.
        """

        timestamp: float
        cpu2irqs: dict[int, dict[str, int]]
        irq_info: dict[str, IRQInfoTypedDict]

# Regular expression to match timestamp lines in the input data.
# TODO: Remove 'timestamp' support in 2027.
_TIMESTAMP_REGEX: Final = re.compile(r"^[Tt]imestamp: (\d+\.\d+)$")

class InterruptsParser:
    """
    Parser for raw interrupts statistics, which may contain multiple snapshots of the
    "/proc/interrupts" file contents separated by "Timestamp: <time_since_epoch>" lines.

    Public methods overview.

    - 'next()' - yield the parsed '/proc/interrupts' snapshots one at a time.
    - 'get_first_and_last()' - return the first and last parsed '/proc/interrupts' snapshots.
    """

    def __init__(self, path: Path | None = None, lines: Iterator[str] | IO[str] | None = None):
        """
        Initialize a class instance. The arguments are as follows.

        Args:
            path: The path to the file containing the interrupts data.
            lines: An iterator or file object providing the lines of the interrupts data.
        """

        if path and lines:
            raise Error("Please specify either 'path' or 'lines', but not both")

        if not path and not lines:
            raise Error("Please specify either 'path' or 'lines'")

        if path and not isinstance(path, Path):
            raise Error("Please provide a Path object for 'path'")

        self._path = path
        self._lines = lines

        # Reject lines with fewer per-CPU counts than CPUs, instead of copying the last count to the
        # missing CPUs.
        self._reject_truncated = False

        # These are initialized in '_next()'. Just type hints here.
        self._timestamp: float
        self._dataset: DataSetTypedDict
        self._last_yielded_dataset: DataSetTypedDict
        self._cpu2irqs: dict[int, dict[str, int]]
        self._irq_info: dict[str, IRQInfoTypedDict]
        self._cpus: list[int]
        self._first_lines: list[str]
        self._yielded_cnt: int

    def _parse_timestamp(self, line: str) -> float | None:
        """
        Parse a (presumably) timestamp line.

        Args:
            line: The line to parse.

        Returns:
            If the line is a timestamp line, return the floating point timestamp value.
            Otherwise, return 'None'.
        """

        match = re.match(_TIMESTAMP_REGEX, line)
        if not match:
            return None

        return float(match[1])

    def _parse_header(self, line: str) -> list[int]:
        """
        Parse the header line of the "/proc/interrupts" table, which contains the CPU numbers.

        Args:
            line: The line to parse.

        Returns:
            The CPU numbers.

        Raises:
            ErrorBadFormat: Bad header format.
        """

        cpus = []
        for elt in line.split():
            elt = elt.strip()
            if not elt.startswith("CPU"):
                raise ErrorBadFormat(f"Bad '/proc/interrupts' header element '{elt}': Should start "
                                     f"with 'CPU'")
            cpu = Trivial.str_to_int(elt[len("CPU"):], what="CPU number")
            if cpu < 0:
                raise ErrorBadFormat(f"Bad '/proc/interrupts' header element '{elt}': Negative CPU "
                                     f"number")
            cpus.append(cpu)

        return cpus

    def _probe(self, lines: Iterator[str] | IO[str]) -> bool:
        """
        Check if the input data looks like raw interrupts statistics.

        Args:
            lines: The lines to probe.

        Returns:
            True if the input data looks like raw interrupt statistics data.

        Raises:
            ErrorBadFormat: The input data is not raw interrupt statistics data.
        """

        try:
            line1 = next(lines)
            line2 = next(lines)
        except StopIteration:
            raise ErrorBadFormat("Too short input (less than 2 lines)") from None

        # The very first line must be a timestamp.
        timestamp = self._parse_timestamp(line1)
        if timestamp is None:
            raise ErrorBadFormat("Not '/proc/interrupts' data: Expected timestamp at the first "
                                 "line")

        self._timestamp = timestamp

        # The second line must be the header.
        self._cpus = self._parse_header(line2)

        self._first_lines = [line1, line2]
        return True

    def _finalise_dataset(self):
        """Compose the final dataset from the parsed data in '_cpu2irqs' and '_irq_info'."""

        if not self._cpu2irqs:
            raise Error("BUG: No CPUs found in the interrupts statistics")
        if not self._irq_info:
            raise Error("BUG: No IRQs found in the interrupts statistics")

        self._dataset["cpu2irqs"] = self._cpu2irqs
        self._dataset["irq_info"] = self._irq_info

    def _parse_line(self, line: str) -> Generator[DataSetTypedDict, None, None]:
        """
        Parse a single line of the raw interrupts statistics file.

        Args:
            line: The line to parse.

        Yields:
            A dataset dictionary containing the parsed '/proc/interrupts' snapshot.
        """

        timestamp = self._parse_timestamp(line)
        if timestamp is not None:
            # A new dataset starts.
            self._timestamp = timestamp

            if not self._dataset:
                # This is the very first dataset.
                if typing.TYPE_CHECKING:
                    self._dataset = DataSetTypedDict(timestamp=self._timestamp)
                else:
                    self._dataset = {"timestamp": self._timestamp}
                return

            self._finalise_dataset()
            yield self._dataset

            self._last_yielded_dataset = self._dataset
            self._yielded_cnt += 1

            if typing.TYPE_CHECKING:
                self._dataset = DataSetTypedDict(timestamp=self._timestamp)
            else:
                self._dataset = {"timestamp": self._timestamp}
            self._cpu2irqs = {}
            self._irq_info = {}
        else:
            if line.startswith("CPU"):
                # This is the header line. Keep in mind that CPUs may go online/offline, which
                # adds/removes CPUs in '/proc/interrupt' snapshots. For this reason, it is necessary
                # to parse all header lines. Otherwise, it would be enough to parse only the first
                # one.
                self._cpus = self._parse_header(line)
                return

            # Drop the trailing ":" symbol.
            irq_num = line.split(maxsplit=1)[0][:-1]
            is_special = not Trivial.is_int(irq_num)

            if is_special:
                # Special names, such as "LOC", have a description column instead of the chip
                # name, HW IRQ, and action columns.
                irq_name = irq_num
                ncols = 1
            else:
                irq_name = f"IRQ{irq_num}"
                ncols = 3

            # The description and the action may contain spaces (e.g., "PCIe PME, pciehp"), so
            # limit the number of splits to keep the last column in one piece.
            elts = line.split(maxsplit=len(self._cpus) + ncols)

            irq_counts = []
            for cpu, irq_cnt in zip(self._cpus, elts[1:]):
                cnt = Trivial.str_to_int(irq_cnt, what=f"{irq_name} count for CPU{cpu}")
                irq_counts.append(cnt)

            if not irq_counts:
                raise ErrorBadFormat(f"No interrupt counts for '{irq_name}'")

            if len(irq_counts) != len(self._cpus):
                # A special name with one count, such as "ERR", is not a truncated line.
                if self._reject_truncated and (not is_special or len(irq_counts) != 1):
                    raise ErrorBadFormat(f"Truncated line: Expected {len(self._cpus)} counts for "
                                         f"'{irq_name}', got {len(irq_counts)}")

                # There are special lines like "MIS" and "ERR", which count various sorts of
                # errors, and they do not have per-CPU counters. Extend the list with the same
                # counter value.
                cnt = irq_counts[-1]
                missing_cnt = len(self._cpus) + 1 - len(irq_counts)
                irq_counts.extend([cnt] * missing_cnt)

            for cpu, irqcnt in zip(self._cpus, irq_counts):
                if cpu not in self._cpu2irqs:
                    self._cpu2irqs[cpu] = {}
                self._cpu2irqs[cpu][irq_name] = irqcnt

            irq_info: IRQInfoTypedDict = {"irq_num": irq_num, "chip_name": None, "hwirq": None,
                                          "action": None, "descr": None}
            cols = elts[len(self._cpus) + 1:]

            if is_special:
                # Some special names, such as "ERR", have no description.
                if cols:
                    irq_info["descr"] = cols[0]
            else:
                # Some of the columns may be missing, such as the action of an IRQ without handlers.
                keys: tuple[Literal["chip_name", "hwirq", "action"], ...] = \
                                                                    ("chip_name", "hwirq", "action")
                for key, val in zip(keys, cols):
                    irq_info[key] = val

            self._irq_info[irq_name] = irq_info

    def _next(self, lines: Iterator[str] | IO[str]) -> Generator[DataSetTypedDict, None, None]:
        """
        Yield dataset dictionaries corresponding to one snapshot of interrupts statistics.

        Args:
            lines: The lines to parse.

        Yields:
            A dataset dictionary containing the parsed '/proc/interrupts' snapshot.

        Raises:
            ErrorBadFormat: The input data is not raw interrupt statistics data.
        """

        self._timestamp = 0.0
        self._dataset = {}
        self._cpu2irqs = {}
        self._irq_info = {}
        self._cpus = []
        self._first_lines = []
        self._last_yielded_dataset = {}
        self._yielded_cnt = 0

        self._probe(lines)

        if len(self._cpus) == 0:
            raise ErrorBadFormat("No CPUs found in the '/proc/interrupts' header")

        for line in itertools.chain(self._first_lines, lines):
            line = line.strip()

            if not line:
                # Skip empty lines.
                continue

            if line.startswith("#"):
                # Assume this is a comment.
                continue

            try:
                yield from self._parse_line(line)
            except ErrorBadFormat as err:
                if line == "Interrupted, exiting":
                    # The helper prints this when interrupted via a signal.
                    break
                raise err.wrap(f"Failed to parse '/proc/interrupts' line '{line}'") from err

        if self._yielded_cnt == 0 and not self._cpu2irqs:
            raise ErrorBadFormat("No '/proc/interrupts' snapshots found")

        if self._cpu2irqs:
            self._finalise_dataset()
            # If the last dataset is incomplete, do not yield it.
            if self._yielded_cnt == 0:
                # No datasets yielded yet, can't really detect if the current one is cut or not,
                # just yield it.
                yield self._dataset
            else:
                last_irqname = next(reversed(self._last_yielded_dataset["irq_info"]), None)
                if next(reversed(self._irq_info), None) == last_irqname:
                    yield self._dataset

    def next(self) -> Generator[DataSetTypedDict, None, None]:
        """
        Yield dictionaries of type 'DataSetTypedDict' corresponding to one snapshot of interrupts
        statistics at a time.

        Yields:
            A dataset dictionary containing the parsed '/proc/interrupts' snapshot.
        """

        opened = False
        try:
            if self._path:
                try:
                    # pylint: disable=consider-using-with
                    self._lines = open(self._path, "r", encoding="utf-8")
                    opened = True
                except OSError as err:
                    errmsg = Error(str(err)).indent(2)
                    raise Error(f"Failed to open '{self._path}':\n{errmsg}") from err

            if typing.TYPE_CHECKING:
                _lines = cast(Iterator[str], self._lines)
            else:
                _lines = self._lines

            try:
                yield from self._next(_lines)
            except OSError as err:
                errmsg = "An error occurred"
                if self._path:
                    errmsg += f" while parsing file '{self._path}'"
                errmsg += f":\n{Error(str(err)).indent(2)}"
                raise Error(errmsg) from err
        finally:
            if opened:
                if typing.TYPE_CHECKING:
                    io_lines = cast(IO[str], self._lines)
                else:
                    io_lines = self._lines
                io_lines.close()
                self._lines = None

    def _locate_last_snapshot(self, fobj: IO[str], max_pos: int | None = None) -> int:
        """
        Locate the file position of the last interrupts statistics snapshot in a file.

        Args:
            fobj: The interrupts statistics file object to search for the last snapshot in.
            max_pos: Limit the search to the first 'max_pos' bytes of the file. In other words,
                     assume that file size is 'max_pos'. If 'None', the file size will be the
                     true size of the file.

        Returns:
            The file position of the last interrupts statistics snapshot in the file.
        """

        # Will search from the end in blocks of size 'block_size'.
        block_size = 4096

        # Get the file size.
        fobj.seek(0, os.SEEK_END)
        file_size = fobj.tell()

        if max_pos is None:
            max_pos = file_size
        elif max_pos > file_size:
            raise Error(f"File '{self._path}' is smaller than the specified size {max_pos}")

        block_size = min(block_size, max_pos)

        last_timestamp_pos = -1

        # Start from the end of the file, and search for the timestamp line in 'block_size' blocks.
        for iteration in range(max_pos // block_size):
            position = max(max_pos - block_size * (iteration + 1), 0)

            fobj.seek(position)

            # Skip the first incomplete line.
            fobj.readline()

            while True:
                prev_pos = fobj.tell()
                if prev_pos > position + block_size:
                    break

                line = fobj.readline()
                if not line:
                    break

                if fobj.tell() >= max_pos:
                    break

                timestamp = self._parse_timestamp(line)
                if timestamp is not None:
                    last_timestamp_pos = prev_pos

            if last_timestamp_pos >= 0:
                break

            if position == 0:
                break

        if last_timestamp_pos < 0:
            raise Error(f"Failed to locate the last interrupts statistics snapshot in "
                        f"'{self._path}' in file positions range of 0-{max_pos}")

        return last_timestamp_pos

    def _parse_last_snapshot(self,
                             fobj: IO[str],
                             max_pos: int | None = None) -> tuple[int, DataSetTypedDict]:
        """
        Parse the last interrupts statistics snapshot in a file.

        Args:
            fobj: The interrupts statistics file object to parse the last snapshot from.
            max_pos: Parse the last snapshot that starts within the first 'max_pos' bytes of
                     the file. 'None' means the whole file.

        Returns:
            A tuple of the file position of the last snapshot and the last snapshot dataset.
        """

        try:
            pos = self._locate_last_snapshot(fobj, max_pos=max_pos)
        except OSError as err:
            errmsg = Error(str(err)).indent(2)
            raise Error(f"I/O error on file '{self._path}':\n{errmsg}") from err

        try:
            fobj.seek(pos)
        except OSError as err:
            errmsg = Error(str(err)).indent(2)
            raise Error(f"Cannot set file position to {pos} for file "
                        f"'{self._path}':\n{errmsg}") from err

        for dataset in self._next(fobj):
            return pos, dataset

        raise Error(f"Failed to locate the last interrupts statistics snapshot in '{self._path}'")

    def get_first_and_last(self) -> tuple[DataSetTypedDict, DataSetTypedDict]:
        """
        Parse and return the first and last interrupts statistics datasets.

        Returns:
            A tuple containing the first and last interrupts statistics datasets. If there is only
            one '/proc/interrupts' snapshot, the first and second elements of the tuple will be the
            same (different objects, same contents).
        """

        if not self._path:
            raise Error("Cannot get first and last snapshots from an iterator, please provide the "
                        "file path instead")

        for dataset1 in self.next():
            break
        else:
            raise Error("BUG: 'next()' yielded no datasets")

        dataset1 = dataset1.copy()

        try:
            fobj = open(self._path, "r", encoding="utf-8")
        except OSError as err:
            errmsg = Error(str(err)).indent(2)
            raise Error(f"Failed to open '{self._path}':\n{errmsg}") from err

        with fobj:
            pos, dataset2 = self._parse_last_snapshot(fobj)

            # The last snapshot is cut if its last IRQ differs from the last IRQ of the first
            # snapshot. Use the second to last snapshot in this case.
            if next(reversed(dataset1["irq_info"])) != next(reversed(dataset2["irq_info"])):
                _, dataset2 = self._parse_last_snapshot(fobj, max_pos=pos)

        return dataset1, dataset2.copy()

class _SnapshotParser(InterruptsParser):
    """Parser for a single '/proc/interrupts' snapshot that rejects truncated lines."""

    def __init__(self, path: Path | None = None, lines: Iterator[str] | IO[str] | None = None):
        """
        Initialize a class instance. The arguments are the same as in
        'InterruptsParser.__init__()'.
        """

        super().__init__(path=path, lines=lines)

        self._reject_truncated = True

def parse_snapshot(text: str) -> DataSetTypedDict:
    """
    Parse a single '/proc/interrupts' snapshot.

    Args:
        text: The '/proc/interrupts' file contents.

    Returns:
        The parsed snapshot. The dataset has no 'timestamp' key.

    Raises:
        ErrorBadFormat: The text is not a single '/proc/interrupts' snapshot.

    Notes:
        - The text must begin with the "CPU0 CPU1 ..." header line. Anything before it, even an
          empty line, causes an error.
        - A line with fewer per-CPU counts than CPUs, such as "25:  4210" instead of
          "25:  4210  3971 ...", is rejected as truncated.
        - A cut that leaves a count for every CPU is not detected. For example, text cut after a
          complete line misses the interrupts after the cut, and "25:  4210  39" instead of
          "25:  4210  3971" gives a wrong CPU1 count. A special name cut to one count is not
          detected either, it looks like "ERR".
        - Comment lines and an "Interrupted, exiting" line are not detected. Comment lines are
          skipped, and the parsing stops at "Interrupted, exiting".
    """

    lines = text.splitlines()
    headers_cnt = 0
    for line in lines:
        line = line.strip()
        if _TIMESTAMP_REGEX.match(line):
            raise ErrorBadFormat(f"Unexpected timestamp line in a '/proc/interrupts' snapshot: "
                                 f"{line}")
        if line.startswith("CPU"):
            headers_cnt += 1

    if headers_cnt != 1:
        raise ErrorBadFormat(f"Expected 1 header line in a '/proc/interrupts' snapshot, found "
                             f"{headers_cnt}")

    # 'InterruptsParser' requires a timestamp line before each snapshot. Add a fake one and drop it
    # from the result.
    lines.insert(0, "Timestamp: 1.0")
    parser = _SnapshotParser(lines=iter(lines))

    for dataset in parser.next():
        del dataset["timestamp"]
        return dataset

    raise Error("BUG: 'InterruptsParser' yielded no datasets")
