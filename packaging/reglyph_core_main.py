"""PyInstaller entry point for the ReGlyph core sidecar.

Without arguments it is the app's JSON-RPC sidecar; with a subcommand
(find, edit, info) it is the command-line interface (plan section 10).
"""

import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("find", "edit", "info", "-h", "--help"):
        from reglyph_core.cli import main as cli

        sys.exit(cli())
    from reglyph_core.rpc.server import main

    main()
