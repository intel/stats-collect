#
# vim: ts=4 sw=4 tw=100 et ai si
#
# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: BSD-3-Clause
#
# Author: Artem Bityutskiy <artem.bityutskiy@linux.intel.com>

"""Test the Ctrl-C handling of the 'main()' functions of the stats-collect tools."""

from __future__ import annotations

import typing

import pytest
from pepclibs.helperlibs import Logging

from statscollecttools import (
    InstallStatsCollect,
    _MakeARelease,
    _StatsCollect,
    _STCAgent,
    _STCAgentIPMIHelper,
    _STCAgentProcInterruptsHelper,
)
from statscollectwls import _STCWLCPUFreqWalk, _STCWLCPUWakeWalk

if typing.TYPE_CHECKING:
    from types import ModuleType
    from typing import Any, Final

# The tool modules with a 'main()' function.
_TOOL_MODULES: Final = (InstallStatsCollect, _MakeARelease, _STCAgent, _STCAgentIPMIHelper,
                        _STCAgentProcInterruptsHelper, _StatsCollect, _STCWLCPUFreqWalk,
                        _STCWLCPUWakeWalk)

@pytest.mark.parametrize("module", _TOOL_MODULES, ids=lambda module: module.__name__)
def test_keyboard_interrupt(module: ModuleType, monkeypatch: pytest.MonkeyPatch):
    """
    Test that 'main()' returns exit code 130 on Ctrl-C.

    Args:
        module: The tool module to test.
        monkeypatch: The pytest monkeypatch fixture.
    """

    def _interrupt(*args: Any, **kwargs: Any):
        """
        Raise 'KeyboardInterrupt', as Ctrl-C does.

        Args:
            *args: Ignored.
            **kwargs: Ignored.

        Raises:
            KeyboardInterrupt: Always.
        """

        raise KeyboardInterrupt

    monkeypatch.setattr(Logging.Logger, "configure", _interrupt)

    exitcode = module.main()
    assert exitcode == 130, f"'{module.__name__}.main()' returned {exitcode}, expected 130"
