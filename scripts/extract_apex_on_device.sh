#!/system/bin/sh
# Runs ON THE DEVICE as root.
#   sh extract_apex_on_device.sh <path-to-MindTheGapps.zip> <output-dir>
#
# The GMS core of MindTheGapps 17 ships as an APEX, not as a plain priv-app.
# The APEX payload is a compressed EROFS image, so the host cannot read it with
# plain zip tools.  We mount it with a loop device here and copy the three
# artifacts the flattened module needs:
#   priv-app/PrebuiltGmsCoreVic@*/PrebuiltGmsCoreVic.apk
#   etc/permissions/privapp_allowlist_com.google.android.gmssystem.xml
#   etc/sysconfig/preinstalled_packages_com.google.android.gmssystem.xml

ZIP="$1"
OUT="$2"

if [ -z "$ZIP" ] || [ -z "$OUT" ]; then
  echo "usage: $0 <gapps.zip> <outdir>"
  exit 2
fi

BB=/data/adb/ksu/bin/busybox
[ -x "$BB" ] || BB=busybox
MOUNT=/system/bin/mount
[ -x "$MOUNT" ] || MOUNT=mount

WORK=/data/local/tmp/mtg_apex_extract
rm -rf "$WORK"
mkdir -p "$WORK" || exit 1

echo ">> extracting apex from $ZIP"
$BB unzip -o "$ZIP" "system/product/apex/*.apex" -d "$WORK" || exit 1
APEX=$(ls "$WORK"/system/product/apex/*.apex 2>/dev/null | head -1)
if [ -z "$APEX" ]; then
  echo "!! no apex found in zip"
  exit 1
fi
echo ">> apex: $APEX"

echo ">> extracting apex_payload.img"
$BB unzip -o "$APEX" apex_payload.img -d "$WORK" || exit 1

mkdir -p "$WORK/mnt"
echo ">> mounting payload (loop, ro)"
$MOUNT -o loop,ro "$WORK/apex_payload.img" "$WORK/mnt" || exit 1

mkdir -p "$OUT"
GMS=$(ls "$WORK"/mnt/priv-app/*/PrebuiltGmsCoreVic.apk 2>/dev/null | head -1)
if [ -z "$GMS" ]; then
  echo "!! PrebuiltGmsCoreVic.apk not found inside apex payload"
  umount "$WORK/mnt"
  exit 1
fi

cp "$GMS" "$OUT/PrebuiltGmsCoreVic.apk" || exit 1
cp "$WORK/mnt/etc/permissions/privapp_allowlist_com.google.android.gmssystem.xml" \
   "$OUT/privapp_allowlist_com.google.android.gmssystem.xml" || exit 1
cp "$WORK/mnt/etc/sysconfig/preinstalled_packages_com.google.android.gmssystem.xml" \
   "$OUT/preinstalled_packages_com.google.android.gmssystem.xml" || exit 1

chmod 666 "$OUT"/* 2>/dev/null
umount "$WORK/mnt"
rm -rf "$WORK"

echo ">> done:"
ls -la "$OUT"
