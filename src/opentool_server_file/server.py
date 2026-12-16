from __future__ import annotations

import sys

from opentool_python.opentool_server import CliArguments, OpenToolServer

from .tool import FileTool


def build_cli_arguments(argv: list[str]) -> CliArguments:
    return (
        CliArguments(argv)
        .add_custom_option(
            "recollConfdir",
            help="Recoll config directory. Defaults to Recoll's default config lookup.",
        )
        .add_custom_multi_option(
            "recollExtraDb",
            help="Extra Recoll index path. Repeatable.",
        )
        .add_custom_option(
            "recollPythonPath",
            help="Path added to PYTHONPATH to locate `recoll` python package.",
        )
        .add_custom_option(
            "recollStemlang",
            default="english",
            help="Stemming language for Recoll query execution.",
        )
        .add_custom_option(
            "recollStemming",
            default="false",
            help="Enable stemming: true/false.",
        )
        .add_custom_option(
            "ripgrepPath",
            help="Path to the ripgrep executable. Defaults to the bundled executable or PATH.",
        )
        .add_custom_option(
            "ripgrepMaxConcurrent",
            default="4",
            help="Maximum concurrent ripgrep searches (1-16).",
        )
    )


def main() -> None:
    cli_arguments = build_cli_arguments(sys.argv[1:])
    server = OpenToolServer(cli_tool=FileTool(), cli_arguments=cli_arguments)
    server.start()


if __name__ == "__main__":
    main()
