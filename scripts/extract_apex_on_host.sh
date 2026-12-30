#!/usr/bin/env bash
# Extract the flattened GMS artifacts from the MindTheGapps APEX on a Linux host.
#
#   sudo bash scripts/extract_apex_on_host.sh <gapps.zip> <outdir>
#
# The GMS core of MindTheGapps 17 is shipped as an APEX whose payload is a
# compressed EROFS image, so plain unzip is not enough - the image has to be
# loop-mounted.  This is what the GitHub Actions workflow uses, so no rooted
# Android device is needed in CI.
#
# Requirements: root (or passwordless sudo), unzip, and an EROFS capable kernel
# (`modprobe erofs` must work; true on ubuntu-latest runners).

set -euo pipefail

ZIP="${1:?usage: extract_apex_on_host.sh <gapps.zip> <outdir>}"
OUT="${2:?usage: extract_apex_on_host.sh <gapps.zip> <outdir>}"

mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"

WORK="$(mktemp -d)"
cleanup() {
  if mountpoint -q "$WORK/mnt" 2>/dev/null; then
    umount "$WORK/mnt" || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

echo ">> extracting apex from $ZIP"
unzip -o -q "$ZIP" 'system/product/apex/*.apex' -d "$WORK"
APEX="$(ls "$WORK"/system/product/apex/*.apex | head -n1)"
echo ">> apex: $APEX"

echo ">> extracting apex_payload.img"
unzip -o -q "$APEX" apex_payload.img -d "$WORK"

modprobe erofs 2>/dev/null || true
if ! grep -qi erofs /proc/filesystems; then
  echo "!! this kernel has no EROFS support; run the extraction on the device instead"
  echo "   (scripts/extract_apex_on_device.sh)"
  exit 1
fi

mkdir -p "$WORK/mnt"
echo ">> mounting payload (loop, ro, erofs)"
mount -t erofs -o loop,ro "$WORK/apex_payload.img" "$WORK/mnt"

GMS="$(ls "$WORK"/mnt/priv-app/*/PrebuiltGmsCoreVic.apk | head -n1)"
cp "$GMS" "$OUT/PrebuiltGmsCoreVic.apk"
cp "$WORK/mnt/etc/permissions/privapp_allowlist_com.google.android.gmssystem.xml" "$OUT/"
cp "$WORK/mnt/etc/sysconfig/preinstalled_packages_com.google.android.gmssystem.xml" "$OUT/"

echo ">> done:"
ls -la "$OUT"
