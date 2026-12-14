"""Entry point of the packaged ReGlyph core on macOS (packaging/build_sidecar.sh).

packaging/macos/reglyph-core.sh starts it with the bundled CPython. Without
arguments it is the app's JSON-RPC sidecar; with a subcommand (``cli.COMMANDS``:
find, edit, compare, info, covers, send-behind) it is the command-line interface
(plan section 10). Worker processes import this
file as ``__mp_main__`` and start nothing.
"""

import os
import sys

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    if os.path.isdir(os.path.join(here, "site-packages")):  # the packaged core folder
        sys.path.insert(0, os.path.join(here, "site-packages"))
        os.environ["REGLYPH_BUNDLE_DIR"] = os.environ.get("REGLYPH_BUNDLE_DIR") or here
    if len(sys.argv) > 1:
        from reglyph_core.cli import COMMANDS, HELP

        if sys.argv[1] in COMMANDS + HELP:
            from reglyph_core.cli import main as cli

            sys.exit(cli())
    from reglyph_core.rpc.server import main

    main()
