#!/system/bin/sh
# MindTheGapps systemless module (self-mounting overlay)
MOD=/data/adb/modules/mtg_gapps
LOG=/data/adb/mtg_gapps.log
exec >> $LOG 2>&1
echo "=== $(date) mtg_gapps post-fs-data ==="

MOUNT=/system/bin/mount
CHCON=/system/bin/chcon
CHOWN=/system/bin/chown
CHMOD=/system/bin/chmod
FIND=/system/bin/find
RESETPROP=/data/adb/ksu/bin/resetprop

# make sure the target partitions are there
n=0
while [ $n -lt 15 ]; do
  [ -d /product/priv-app ] && [ -d /system_ext/priv-app ] && break
  sleep 1
  n=$((n+1))
done
echo "partitions ready after ${n}s"

# already mounted (e.g. soft reboot) -> nothing to do
if grep " /product " /proc/self/mountinfo 2>/dev/null | grep -q " overlay "; then
  echo "already mounted, skipping"
  exit 0
fi

prep() {
  SRC="$1"
  if [ ! -d "$SRC" ]; then
    echo "ERROR: missing payload $SRC"
    return 1
  fi
  $CHOWN -R 0:0 "$SRC"
  $FIND "$SRC" -type d -exec $CHMOD 0755 {} \;
  $FIND "$SRC" -type f -exec $CHMOD 0644 {} \;
  $CHCON -R u:object_r:system_file:s0 "$SRC"
  echo "prepared $SRC"
  return 0
}

overlay() {
  TARGET="$1"
  SRC="$2"
  WORK="$3"
  rm -rf "$WORK"
  mkdir -p "$WORK"
  $MOUNT -t overlay overlay -o "lowerdir=$TARGET,upperdir=$SRC,workdir=$WORK" "$TARGET"
  rc=$?
  echo "overlay $TARGET rc=$rc"
  return $rc
}

prep "$MOD/product" && overlay /product "$MOD/product" /data/adb/mtg_gapps_work_product
prep "$MOD/system_ext" && overlay /system_ext "$MOD/system_ext" /data/adb/mtg_gapps_work_system_ext

# props normally set by /product/etc/init/gapps.rc (init already parsed rc files)
$RESETPROP ro.com.google.gmsversion 17_202606
$RESETPROP ro.opa.eligible_device true
echo "props: gmsversion=$(getprop ro.com.google.gmsversion) opa=$(getprop ro.opa.eligible_device)"

echo "=== $(date) done ==="
