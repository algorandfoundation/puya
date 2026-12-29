import sys
from importlib.metadata import version
from multiprocessing import freeze_support

import cyclopts

from puya.errors import PuyaExitError
from puya.log import LogFormat, LogLevel, configure_logging, get_logger
from puya.main import main
from puya.service import start_puya_service
from puya.utils import read_text_from_maybe_compressed_file

# Required to support multiprocessing in pyinstaller binaries
freeze_support()
logger = get_logger(__name__)

app = cyclopts.App(version=f"puya {version("puyapy")}", help_on_error=True)


@app.default()
def puya(
    *,
    awst: cyclopts.types.ExistingFile,
    options: cyclopts.types.ExistingFile,
    source_annotations: cyclopts.types.ExistingFile | None = None,
    log_level: LogLevel = LogLevel.info,
    log_format: LogFormat = LogFormat.default,
) -> None:
    """
    Compiles AWST

    Parameters:
        awst: Path to the AWST JSON file. The file may be compressed.
        options: Path to the options JSON file.
        source_annotations: Optional path to a source annotations JSON file.
        log_level: The minimum log level to be used for logging.
        log_format: The format in which log messages will be output.
    """
    sys.set_int_max_str_digits(10000)  # Required for formatting 32768-bit numbers
    configure_logging(min_log_level=log_level, log_format=log_format)
    awst_json = read_text_from_maybe_compressed_file(awst)
    options_json = options.read_text("utf8")
    source_annotations_json = None
    if source_annotations:
        source_annotations_json = source_annotations.read_text("utf8")
    try:
        main(
            options_json=options_json,
            awst_json=awst_json,
            source_annotations_json=source_annotations_json,
        )
    except PuyaExitError as ex:
        sys.exit(ex.exit_code)


@app.command
def serve(*, log_level: LogLevel = LogLevel.info) -> None:
    """
    Run in service mode, for use by Puya Language Servers

    Parameters:
        log_level: The minimum log level to be used for logging.
    """
    # log to stderr to prevent interference with jsonrpc
    configure_logging(min_log_level=log_level, file=sys.stderr)
    start_puya_service()


if __name__ == "__main__":
    app()
