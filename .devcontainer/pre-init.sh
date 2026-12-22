#!/bin/bash
# Runs on the HOST (via devcontainer.json initializeCommand) before the container starts.
# VS Code Dev Containers streams ~/.gitconfig into the container. If it is a directory, the
# stream fails with "unexpected end of parent stream", so stop here with a clear message.

set -euo pipefail

gcfg="$HOME/.gitconfig"
if [ -d "$gcfg" ]; then
    echo "ERROR: $gcfg is a directory, but Git needs a file. Move it away, for example with" >&2
    echo "  mv \"$gcfg\" \"$gcfg.bak\" && touch \"$gcfg\"" >&2
    echo "then reopen the container." >&2
    exit 1
fi
