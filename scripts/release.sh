#!/bin/bash
set -euo pipefail
if [ "${1:-}" = "--help" ]; then
  cat <<'HELP'
Builds the release archive for Linux on x86-64 into dist/.

  scripts/release.sh

The binary embeds the path of its source files for error messages, so the build runs through the
fixed path /tmp/brill-build (a link to this repository): the same source and the same compiler then
give the same binary, whatever directory the repository is in. The archive holds the binary, brill's
LICENSE and NOTICE, and Rattle's LICENSE and NOTICE in third_party/rattle/, because parts of Rattle's
standard library are in the binary. dist/SHA256SUMS has the SHA-256 of the archive and of the binary.

Environment: RATTLE and RATTLE_PROOFS, as for scripts/build.sh.
HELP
  exit 0
fi
ROT=$(cd "$(dirname "$0")/.." && pwd)
R=${RATTLE:-$HOME/.local/share/rattle/repo/rattle}
LINK=/tmp/brill-build
DIST=$ROT/dist

ln -sfn "$ROT" "$LINK"
SOURCE=$LINK OUT=$ROT/data/release "$ROT/scripts/build.sh"
rm -f "$LINK"
BIN=$ROT/data/release/brill

if grep -a -q -e "$HOME" -e "$ROT" "$BIN"; then
  echo "the binary contains a path from this machine" >&2
  exit 1
fi
VERSION=$("$BIN" --version | cut -d' ' -f2)
NAME=brill-x86_64-linux

rm -rf "$DIST"
mkdir -p "$DIST/$NAME/third_party/rattle"
chmod 755 "$DIST/$NAME" "$DIST/$NAME/third_party" "$DIST/$NAME/third_party/rattle"
cp "$BIN" "$ROT/LICENSE" "$ROT/NOTICE" "$DIST/$NAME/"
cp "$R/LICENSE" "$R/NOTICE" "$DIST/$NAME/third_party/rattle/"
chmod 755 "$DIST/$NAME/brill"
chmod 644 "$DIST/$NAME/LICENSE" "$DIST/$NAME/NOTICE" "$DIST/$NAME"/third_party/rattle/*
tar --sort=name --mtime='2026-01-01 00:00:00Z' --owner=0 --group=0 --numeric-owner -C "$DIST" -cf - "$NAME" | gzip -n -9 > "$DIST/$NAME.tar.gz"
cp "$BIN" "$DIST/brill"
(cd "$DIST" && sha256sum "$NAME.tar.gz" brill > SHA256SUMS)
rm -rf "$DIST/$NAME"
cat "$DIST/SHA256SUMS"
