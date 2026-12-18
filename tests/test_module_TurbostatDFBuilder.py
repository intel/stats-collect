# vim: ts=4 sw=4 tw=100 et ai si
#
# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: BSD-3-Clause
#
# Author: Artem Bityutskiy <artem.bityutskiy@linux.intel.com>

"""Tests for the 'TurbostatDFBuilder' module."""

# pylint: disable=protected-access

from __future__ import annotations

import pytest
from pepclibs.helperlibs.Exceptions import Error

from statscollectlibs.dfbuilders import _TurbostatDFBuilder


def test_bad_scope_error_message():
    """Test that the unsupported scope error message includes the scope name."""

    builder = _TurbostatDFBuilder.TurbostatDFBuilder()

    with pytest.raises(Error, match="unsupported scope 'Package'"):
        builder._build_cols_dict({}, "Package")
