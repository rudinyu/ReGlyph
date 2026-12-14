"""Starts the ReGlyph core in the Windows folder assembled on macOS (ADR 0005).

There ``reglyph-core.exe`` is the python.org embeddable interpreter under another
name, so the program is started from here, which the interpreter imports as it
comes up. Worker processes are the same interpreter started with ``-c``: they
must get an ordinary Python, not a second core.
"""

import os
import sys

def is_worker(args: list[str]) -> bool:
    """``args``: the interpreter's own command line, without the program name."""
    return "-c" in args or "--multiprocessing-fork" in args


VC_REDIST = "https://aka.ms/vs/17/release/vc_redist.x64.exe"


def run(args: list[str]) -> int:
    # Everything, the imports too, is inside the try: an error left to ``site``
    # would be printed and forgotten, and the interpreter would then sit reading
    # the shell's requests as a script, so that every one of them timed out.
    try:
        cli = False
        if args:  # the subcommands are cli.COMMANDS; without arguments nothing more is imported
            from reglyph_core.cli import COMMANDS, HELP

            cli = args[0] in COMMANDS + HELP
        if cli:
            from reglyph_core.cli import main

            sys.argv = ["reglyph", *args]
        else:
            from reglyph_core.rpc.server import main

            sys.argv = ["reglyph-core"]
        return int(main() or 0)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else int(e.code is not None)
    except BaseException as e:
        import traceback

        traceback.print_exc()
        if isinstance(e, ImportError) and "DLL load failed" in str(e):
            print("[core] Install the Microsoft Visual C++ Redistributable (x64), then start ReGlyph again: "
                  + VC_REDIST, file=sys.stderr)
        return 1


os.environ["REGLYPH_BUNDLE_DIR"] = os.environ.get("REGLYPH_BUNDLE_DIR") or os.path.dirname(os.path.abspath(__file__))
if not is_worker(sys.orig_argv[1:]):
    status = run(sys.orig_argv[1:])
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.flush()
    os._exit(status)  # never fall through to an interactive interpreter
