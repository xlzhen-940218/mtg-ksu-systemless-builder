#!/usr/bin/env python3
"""One-click builder: MindTheGapps 17.0.0 arm64 -> self-mounting KernelSU module.

    python build.py                     # download + verify + extract GMS + pack
    python build.py --src gapps.zip     # use a local MindTheGapps zip
    python build.py --gms-dir DIR       # skip device extraction, use prepared files

Why this exists
---------------
1. The stock MindTheGapps zip is a recovery installer that writes into /system,
   /product and /system_ext.  On this device /system_ext has ~1.4 MB free and
   /vendor is full, so a recovery flash cannot work.
2. KernelSU-Next "legacy" on this device does NOT perform magic mount
   (`ksud module metamodule` -> Unsupported, and a probe module with a `system/`
   tree produced zero mounts), so a normal Magisk-style GApps module would be
   installed but never mounted.
3. GMS core ships as an APEX whose payload is a compressed EROFS image.

So the module here mounts overlayfs over /product and /system_ext from its own
post-fs-data.sh, and the GMS APEX is flattened into a plain priv-app.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
SCRIPTS = ROOT / "scripts"

DEFAULT_URL = (
    "https://github.com/MindTheGapps/17.0.0-arm64/releases/download/"
    "MindTheGapps-17.0.0-arm64-20261127_104311/"
    "MindTheGapps-17.0.0-arm64-20261127_104311.zip"
)
DEFAULT_SHA256 = "3e4cbb79d9b5caf74ebbbfaacf2097a59c48ad9432eaeff4c879842fda3bbd75"
DEFAULT_OUT = ROOT / "dist" / "MindTheGapps-17.0.0-arm64-ksu-systemless.zip"

DEVICE_SCRIPT = "/data/local/tmp/extract_apex_on_device.sh"
DEVICE_OUT = "/sdcard/Download/mtg_gapps_build"
DEVICE_ZIP_DEFAULT = "/sdcard/Download/MindTheGapps-17.0.0-arm64.zip"

# entries of the stock zip that must NOT end up in the module
SKIP_PREFIX = (
    "product/apex/",                    # GMS apex is flattened instead
    "product/priv-app/VelvetTitan/",    # duplicate package with Velvet
)
SKIP_EXACT = {
    # only meaningful when the real apex is installed
    "product/etc/sysconfig/allowed_apex_com.google.android.gmssystem.xml",
    # init already parsed /product/etc/init before post-fs-data; props are set with resetprop
    "product/etc/init/gapps.rc",
}

GMS_APK_DEST = "product/priv-app/PrebuiltGmsCore/PrebuiltGmsCoreVic.apk"
GMS_XML_DESTS = {
    "privapp_allowlist_com.google.android.gmssystem.xml":
        "product/etc/permissions/privapp_allowlist_com.google.android.gmssystem.xml",
    "preinstalled_packages_com.google.android.gmssystem.xml":
        "product/etc/sysconfig/preinstalled_packages_com.google.android.gmssystem.xml",
}


def log(msg: str) -> None:
    print(f">> {msg}", flush=True)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path, proxy: str | None) -> None:
    import urllib.request

    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    log(f"downloading {url}")
    with opener.open(url) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out, 1 << 20)
    log(f"downloaded {dest.stat().st_size / 1048576:.1f} MB")


def adb(*args: str, serial: str | None = None) -> str:
    cmd = ["adb"]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"adb failed: {' '.join(cmd)}\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout


def fetch_gms_from_device(src_zip: Path, workdir: Path, device_zip: str | None,
                          serial: str | None) -> dict[str, Path]:
    """Extract the flattened GMS artifacts using the device (root + loop mount)."""
    remote_zip = device_zip or DEVICE_ZIP_DEFAULT

    if device_zip:
        log(f"using zip already on device: {remote_zip}")
    else:
        log(f"pushing source zip to {remote_zip}")
        adb("push", str(src_zip), remote_zip, serial=serial)

    log("pushing extraction helper")
    adb("push", str(SCRIPTS / "extract_apex_on_device.sh"), DEVICE_SCRIPT, serial=serial)

    log("extracting apex payload on device")
    out = adb("shell", f"su -c 'sh {DEVICE_SCRIPT} {remote_zip} {DEVICE_OUT}'",
              serial=serial)
    print(out.strip())

    local = workdir / "gms"
    local.mkdir(parents=True, exist_ok=True)
    adb("pull", DEVICE_OUT, str(local), serial=serial)

    files: dict[str, Path] = {}
    for name in ["PrebuiltGmsCoreVic.apk", *GMS_XML_DESTS]:
        found = list(local.rglob(name))
        if not found:
            raise SystemExit(f"device extraction did not produce {name}")
        files[name] = found[0]
    return files


def load_gms_from_dir(gms_dir: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for name in ["PrebuiltGmsCoreVic.apk", *GMS_XML_DESTS]:
        p = gms_dir / name
        if not p.is_file():
            raise SystemExit(f"--gms-dir is missing {name}")
        files[name] = p
    return files


def build(src_zip: Path, gms: dict[str, Path], out_zip: Path) -> None:
    src = zipfile.ZipFile(src_zip)

    names = set(src.namelist())
    if "system/product/apex/com.google.android.gmssystem.prodvic.apex" not in names:
        raise SystemExit("source zip does not contain the expected GMS apex")

    bp = src.read("build.prop").decode("utf-8", "replace")
    log("source build.prop: " + " ".join(bp.split()))

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()

    out = zipfile.ZipFile(out_zip, "w", zipfile.ZIP_STORED, allowZip64=True)

    out.writestr("module.prop", (TEMPLATES / "module.prop").read_text(encoding="utf-8"))
    for script in ("post-fs-data.sh", "uninstall.sh"):
        zi = zipfile.ZipInfo(script)
        zi.external_attr = (0o755 << 16)
        out.writestr(zi, (TEMPLATES / script).read_text(encoding="utf-8"))

    copied = 0
    payload = 0
    skipped: list[str] = []

    for info in src.infolist():
        name = info.filename
        if name.endswith("/"):
            continue
        if name.startswith("system/product/"):
            dest = "product/" + name[len("system/product/"):]
        elif name.startswith("system/system_ext/"):
            dest = "system_ext/" + name[len("system/system_ext/"):]
        else:
            skipped.append(name)
            continue
        if dest.startswith(SKIP_PREFIX) or dest in SKIP_EXACT:
            skipped.append(name)
            continue

        with src.open(info) as fsrc, out.open(dest, "w") as fdst:
            while True:
                chunk = fsrc.read(1 << 20)
                if not chunk:
                    break
                fdst.write(chunk)
        copied += 1
        payload += info.file_size

    # flattened GMS core from the apex payload
    with gms["PrebuiltGmsCoreVic.apk"].open("rb") as f:
        out.writestr(GMS_APK_DEST, f.read())
    payload += gms["PrebuiltGmsCoreVic.apk"].stat().st_size
    copied += 1

    for name, dest in GMS_XML_DESTS.items():
        out.writestr(dest, gms[name].read_text(encoding="utf-8"))
        copied += 1

    out.close()
    src.close()

    log(f"entries packed: {copied}")
    log(f"payload: {payload / 1048576:.1f} MB")
    log(f"module zip: {out_zip} ({out_zip.stat().st_size / 1048576:.1f} MB)")
    log(f"skipped {len(skipped)} entries:")
    for s in skipped:
        print(f"   - {s}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, help="local MindTheGapps zip (skip download)")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--sha256", default=DEFAULT_SHA256)
    ap.add_argument("--no-verify", action="store_true", help="skip sha256 check")
    ap.add_argument("--proxy", help="http(s) proxy for the download")
    ap.add_argument("--gms-dir", type=Path,
                    help="directory with PrebuiltGmsCoreVic.apk and the two gmssystem xml files")
    ap.add_argument("--device-zip", help="path of the gapps zip already on the device")
    ap.add_argument("--serial", help="adb serial")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="mtg-build-"))
    try:
        if args.src:
            src_zip = args.src
        else:
            src_zip = workdir / "MindTheGapps.zip"
            download(args.url, src_zip, args.proxy)

        if not src_zip.is_file():
            raise SystemExit(f"source zip not found: {src_zip}")

        if not args.no_verify and args.sha256:
            got = sha256(src_zip)
            log(f"sha256: {got}")
            if got.lower() != args.sha256.lower():
                raise SystemExit("sha256 mismatch - refusing to build")
            log("sha256 OK")

        if args.gms_dir:
            gms = load_gms_from_dir(args.gms_dir)
        else:
            gms = fetch_gms_from_device(src_zip, workdir, args.device_zip, args.serial)

        build(src_zip, gms, args.out)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    print("\nnext step:")
    print(f"   python install.py {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
