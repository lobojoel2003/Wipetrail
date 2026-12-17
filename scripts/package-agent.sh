#!/bin/sh
# Package the ShredOS agent, its init script and the image build script.
#   sh scripts/package-agent.sh 1.0.0 [outdir]
set -eu
VERSION="$1"
OUT="${2:-dist}"
NAME="wipetrail-agent-$VERSION"
mkdir -p "$OUT"
tar --owner=0 --group=0 --sort=name --exclude=.keep \
    --transform "s,^agent,$NAME," --transform "s,^LICENSE,$NAME/LICENSE," \
    -czf "$OUT/$NAME.tar.gz" agent LICENSE
echo "$OUT/$NAME.tar.gz"
