# vim: ts=4 sw=4 tw=100 et ai si
#
# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: BSD-3-Clause
#
# Author: Artem Bityutskiy <artem.bityutskiy@linux.intel.com>

"""
Implement the 'install-stats-collect' tool and provide a public 'install_stats_collect()' API.

The 'install_stats_collect()' function installs 'stats-collect' into a virtual environment.
'pepc' must be installed into the same virtual environment first, since 'stats-collect' depends
on it. Use 'InstallPepc.install_pepc()' for that.
"""

from __future__ import annotations

import types
import typing
from pathlib import Path

try:
    argcomplete: types.ModuleType | None
    import argcomplete
except ImportError:
    # We can live without argcomplete, we only lose tab completions.
    argcomplete = None

from pepclibs.helperlibs import ProcessManager, ArgParse, Logging, Trivial
from pepclibs.helperlibs.Exceptions import Error
from pepctools import PythonPrjInstaller, InstallPepc

if typing.TYPE_CHECKING:
    import argparse
    from typing import Final, Literal
    from pepclibs.helperlibs.ArgParse import SSHArgsTypedDict
    from pepclibs.helperlibs.ProcessManager import ProcessManagerType
    from pepctools.PythonPrjInstaller import SudoAliasStyleType

    class _CmdlineArgsTypedDict(SSHArgsTypedDict, total=False):
        """
        A typed dictionary for command-line arguments of this tool. Includes all attributes from
        'SSHArgsTypedDict', plus the following:

        Attributes:
            install_path: The path to install 'stats-collect' to.
            src_path: The path to install 'stats-collect' from (a filesystem path or a Git URL).
            no_pkg_install: Do not install missing OS packages.
            no_rcfile: Do not modify the user's shell RC file (e.g. '.bashrc').
            no_sudo_alias: Prevent adding the 'sudo' alias to the shell RC file.
            sudo_alias_style: The style of the 'sudo' alias to add. One of 'refresh' or 'wrap'.
                             Empty string means use the per-tool default.
        """

        install_path: Path
        src_path: str
        no_pkg_install: bool
        no_rcfile: bool
        no_sudo_alias: bool
        sudo_alias_style: SudoAliasStyleType | Literal[""]

_VERSION: Final[str] = "0.1"
_TOOLNAME: Final[str] = "install-stats-collect"

_LOG = Logging.getLogger(f"{Logging.MAIN_LOGGER_NAME}.stats-collect")

# The upstream 'stats-collect' project Git URL and branch.
STC_GIT_INSTALL_SRC: Final[str] = "git+https://github.com/intel/stats-collect.git@release"

# The tools stats-collect relies on to be installed and to operate.
STC_DEPENDENCIES: Final[tuple[str, ...]] = (
    "pip3",
    "cat",
    "id",
    "taskset",
    "uname",
    "ps")

# Directories and files to exclude when copying stats-collect project sources to a remote host.
STC_COPY_EXCLUDE: Final[tuple[str, ...]] = ("/tests", "/docs", "**/*.md", ".*")

def _get_pepc_min_version() -> str:
    """
    Read the minimum required pepc version from the '# Requires: pepc>=X.Y.Z' comment in
    'pyproject.toml'.

    Returns:
        The minimum pepc version string (e.g. '2.0.1').
    """

    prefix = "# Requires: pepc>="
    pyproject_path = Path(__file__).parent.parent / "pyproject.toml"

    try:
        with open(pyproject_path, "r", encoding="utf-8") as fobj:
            for line in fobj:
                if line.startswith(prefix):
                    return line[len(prefix):].strip()
    except OSError as err:
        raise Error(f"Failed to read '{pyproject_path}': {err}") from err

    raise Error(f"BUG: Failed to find the '{prefix}' line in '{pyproject_path}'")

def _build_arguments_parser() -> ArgParse.ArgsParser:
    """
    Build and return the command-line arguments parser.

    Returns:
        An initialized command-line arguments parser object.
    """

    text = f"""{_TOOLNAME} - install 'stats-collect' on the local or a remote host into a Python
               virtual environment."""
    parser = ArgParse.ArgsParser(description=text, prog=_TOOLNAME, ver=_VERSION)
    ArgParse.add_ssh_options(parser)

    text = f"""Installation directory on the target host
               (default: '{PythonPrjInstaller.DEFAULT_INSTALL_PATH}')."""
    parser.add_argument("-p", "--install-path", type=Path, help=text)

    text = f"""Installation source: a local directory path or a Git URL
               (default: '{STC_GIT_INSTALL_SRC}')."""
    parser.add_argument("-s", "--src-path", help=text)

    text = """Do not install missing OS packages required for 'stats-collect' to work."""
    parser.add_argument("--no-pkg-install", action="store_true", help=text)

    text = """Do not modify the user's shell RC file (e.g. '.bashrc'). By default, the installer
              adds a line to the shell RC file to set up the 'stats-collect' environment."""
    parser.add_argument("--no-rcfile", action="store_true", help=text)

    text = """By default, the installer adds a 'sudo' alias for 'stats-collect' to the shell RC
              file so that 'stats-collect' commands always run with the required privileges. Use
              this option to prevent adding the alias."""
    parser.add_argument("--no-sudo-alias", action="store_true", help=text)

    text = """The style of the 'sudo' alias to add when one is needed. 'refresh' pre-authorizes
              'sudo' credentials before each invocation. 'wrap' runs the entire process under
              'sudo', preserving the virtual environment configuration. Currently, 'refresh' is
              supported only for 'pepc'. If 'refresh' is selected, it is used for 'pepc' and
              'wrap' is used for 'stats-collect'. Refresh support for 'stats-collect' is planned
              for a future release. Default: 'refresh' for 'pepc', 'wrap' for 'stats-collect'."""
    parser.add_argument("--sudo-alias-style", choices=["refresh", "wrap"], default="",
                        help=text)

    if argcomplete is not None:
        getattr(argcomplete, "autocomplete")(parser)

    return parser

def _parse_arguments() -> argparse.Namespace:
    """
    Parse the command-line arguments.

    Returns:
        argparse.Namespace: The parsed arguments.
    """

    parser = _build_arguments_parser()
    args = parser.parse_args()

    return args

def _get_cmdline_args(args: argparse.Namespace) -> _CmdlineArgsTypedDict:
    """
    Format command-line arguments into a typed dictionary.

    Args:
        args: Command-line arguments namespace.

    Returns:
        A dictionary containing the parsed command-line arguments.
    """

    cmdl: _CmdlineArgsTypedDict = {**ArgParse.format_ssh_args(args)}

    install_path = args.install_path
    cmdl["install_path"] = install_path if install_path else PythonPrjInstaller.DEFAULT_INSTALL_PATH

    src_path = args.src_path
    cmdl["src_path"] = src_path if src_path else STC_GIT_INSTALL_SRC

    cmdl["no_pkg_install"] = args.no_pkg_install
    cmdl["no_rcfile"] = args.no_rcfile
    cmdl["no_sudo_alias"] = args.no_sudo_alias

    sudo_alias_style = args.sudo_alias_style
    if sudo_alias_style and cmdl["no_sudo_alias"]:
        raise Error("The '--no-sudo-alias' and '--sudo-alias-style' options are mutually "
                    "exclusive")

    if cmdl["no_rcfile"] and cmdl["no_sudo_alias"]:
        raise Error("The '--no-sudo-alias' and '--no-rcfile' options are mutually exclusive")

    cmdl["sudo_alias_style"] = sudo_alias_style

    return cmdl

def install_stats_collect(pman: ProcessManagerType,
                          src: str,
                          install_path: Path = PythonPrjInstaller.DEFAULT_INSTALL_PATH,
                          no_pkg_install: bool = False,
                          no_rcfile: bool = False,
                          no_sudo_alias: bool = False,
                          sudo_alias_style: SudoAliasStyleType = "refresh",
                          min_version: str = "") -> None:
    """
    Install 'stats-collect' on the target host into a Python virtual environment.

    Note: 'pepc' must be installed into the same virtual environment first, since 'stats-collect'
    depends on it. Use 'InstallPepc.install_pepc()' for that.

    Args:
        pman: The process manager object that defines the target host.
        src: Installation source for 'stats-collect': a local directory path or a Git URL.
        install_path: Installation directory on the target host.
        no_pkg_install: Do not install missing OS packages.
        no_rcfile: Do not modify the user's shell RC file.
        no_sudo_alias: Prevent adding a 'sudo' alias to the RC file.
        sudo_alias_style: The style of the 'sudo' alias ('refresh' or 'wrap').
        min_version: Minimum required stats-collect version (e.g. '1.0.30').
    """

    installer = PythonPrjInstaller.PythonPrjInstaller("stats-collect", src, pman=pman,
                                                      install_path=install_path,
                                                      logging=True)
    if not no_pkg_install:
        installer.install_dependencies(STC_DEPENDENCIES)

    installer.install(exclude=STC_COPY_EXCLUDE)
    installer.create_rc_file()

    if not no_rcfile and not no_sudo_alias:
        # 'refresh' is not yet supported for 'stats-collect'. Use 'wrap' and notify the user.
        if sudo_alias_style == "refresh":
            _LOG.notice("Refresh sudo alias style is not yet supported for 'stats-collect'. "
                        "Using 'wrap' for 'stats-collect'.")
        installer.add_sudo_aliases(("stats-collect",), style="wrap")

    if not no_rcfile:
        installer.hookup_rc_file()
    else:
        _LOG.info("Skipping shell RC file hookup%s, run '. %s' to configure "
                  "the 'stats-collect' environment manually.", pman.hostmsg, installer.rcfile_path)

    if min_version:
        stc_bin = installer.install_path / "bin" / "stats-collect"
        stdout, _ = pman.run_verify(f"'{stc_bin}' --version")
        installed_version = stdout.strip()
        what = "stats-collect version component"
        installed_ver = tuple(Trivial.str_to_int(num, what=what)
                              for num in Trivial.split_csv_line(installed_version, sep="."))
        min_ver = tuple(Trivial.str_to_int(num, what=what)
                        for num in Trivial.split_csv_line(min_version, sep="."))
        if installed_ver < min_ver:
            raise Error(f"Installed stats-collect version is {installed_version}, but minimum "
                        f"required version is {min_version}")

def _main(pman: ProcessManagerType, cmdl: _CmdlineArgsTypedDict):
    """
    The main body of the tool.

    Args:
        pman: The process manager object that defines the target host.
        cmdl: The command-line arguments description dictionary.
    """

    _LOG.info("Installing 'pepc' (required dependency of 'stats-collect')%s", pman.hostmsg)

    src_path = cmdl["src_path"]
    if src_path.startswith(("git+", "http://", "https://")):
        pepc_src = InstallPepc.PEPC_GIT_INSTALL_SRC
    else:
        pepc_src = str(Trivial.realpath(src_path).parent / "pepc")

    pepc_min_version = _get_pepc_min_version()

    InstallPepc.install_pepc(pman, pepc_src, install_path=cmdl["install_path"],
                             no_pkg_install=cmdl["no_pkg_install"],
                             no_rcfile=cmdl["no_rcfile"],
                             no_sudo_alias=cmdl["no_sudo_alias"],
                             sudo_alias_style=cmdl["sudo_alias_style"] or "refresh",
                             min_version=pepc_min_version)

    _LOG.info("Installing 'stats-collect'%s", pman.hostmsg)

    install_stats_collect(pman, cmdl["src_path"],
                          install_path=cmdl["install_path"],
                          no_pkg_install=cmdl["no_pkg_install"],
                          no_rcfile=cmdl["no_rcfile"],
                          no_sudo_alias=cmdl["no_sudo_alias"],
                          sudo_alias_style=cmdl["sudo_alias_style"] or "wrap")

def main():
    """
    The 'install-stats-collect' tool entry point. Parse command-line arguments, install 'pepc',
    then install 'stats-collect'.

    Returns:
        The program exit code.
    """

    try:
        # Configure the root 'main' logger, not the child 'main.stats-collect', so that debug
        # messages from pepclibs ('main.pepc.*') are also captured.
        Logging.getLogger(Logging.MAIN_LOGGER_NAME).configure(prefix=_TOOLNAME)

        args = _parse_arguments()
        cmdl = _get_cmdline_args(args)

        with ProcessManager.get_pman(cmdl["hostname"], username=cmdl["username"],
                                     privkeypath=cmdl["privkey"]) as pman:
            _main(pman, cmdl)
    except KeyboardInterrupt:
        _LOG.info("\nInterrupted, exiting")
        return 130
    except Error as err:
        _LOG.debug_print_stacktrace()
        _LOG.error(str(err))
        return 1

    return 0
