#!/bin/sh
# Build a Wipetrail-flavored ShredOS image: upstream ShredOS plus the
# Wipetrail agent, started at boot from a Buildroot root filesystem overlay.
#
#   agent/shredos/build-image.sh [shredos-git-ref] [workdir]
#
# Needs the ShredOS build prerequisites (see the ShredOS README) and a few
# hours of CPU on the first build. The finished image is in
# <workdir>/shredos/output/images/.
set -eu

REF="${1:-master}"
WORKDIR="${2:-$(pwd)/build}"
HERE="$(cd "$(dirname "$0")" && pwd)"
OVERLAY="$WORKDIR/wipetrail-overlay"

mkdir -p "$WORKDIR"
if [ ! -d "$WORKDIR/shredos/.git" ]; then
    git clone https://github.com/PartialVolume/shredos.x86_64.git "$WORKDIR/shredos"
fi
git -C "$WORKDIR/shredos" fetch --tags origin
git -C "$WORKDIR/shredos" checkout "$REF"

# Assemble the overlay: init script + agent.
rm -rf "$OVERLAY"
cp -R "$HERE/overlay" "$OVERLAY"
install -m 0755 "$HERE/../wipetrail-agent" "$OVERLAY/usr/bin/wipetrail-agent"

# Add the overlay to every ShredOS defconfig, keeping ShredOS's own overlay.
cd "$WORKDIR/shredos"
for config in configs/shredos*_defconfig; do
    [ -f "$config" ] || continue
    if grep -q '^BR2_ROOTFS_OVERLAY=' "$config"; then
        if ! grep -q "$OVERLAY" "$config"; then
            sed -i "s|^BR2_ROOTFS_OVERLAY=\"\\(.*\\)\"|BR2_ROOTFS_OVERLAY=\"\\1 $OVERLAY\"|" "$config"
        fi
    else
        echo "BR2_ROOTFS_OVERLAY=\"$OVERLAY\"" >>"$config"
    fi
    echo "Overlay added to $config"
done

DEFCONFIG="${SHREDOS_DEFCONFIG:-shredos_defconfig}"
make "$DEFCONFIG"
make
echo
echo "Done. Images:"
ls -1 output/images/*.img 2>/dev/null || ls -1 output/images/
cat <<'NEXT'

Next steps
  1. Write the .img to a USB stick (dd, Rufus, balenaEtcher).
  2. On the stick's boot partition, add to the kernel command line in the
     GRUB configuration:
       wipetrail_server=http://<wipetrail-host>:8000 wipetrail_token=<station token>
     and make sure nwipe verifies its work, e.g. nwipe_options="--method=prng --verify=last"
  3. Boot a donated laptop from the stick. Its record in Wipetrail updates
     when the wipe finishes.
NEXT
