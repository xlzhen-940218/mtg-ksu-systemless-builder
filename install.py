#!/usr/bin/env python3
"""Push the built module to the device, install it with ksud, reboot and verify.

    python install.py dist/MindTheGapps-17.0.0-arm64-ksu-systemless.zip

Requires: adb in PATH, device with KernelSU(-Next) root reachable via `su -c`.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

REMOTE_ZIP = "/data/local/tmp/mtg_gapps_module.zip"


def adb(*args: str, serial: str | None = None, check: bool = True) -> str:
    cmd = ["adb"]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit(f"adb failed ({' '.join(cmd)}):\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout


def root_shell(script: str, serial: str | None = None, check: bool = True) -> str:
    # one single argument so the quoting survives on every host platform
    return adb("shell", f"su -c '{script}'", serial=serial, check=check)


def wait_for_boot(serial: str | None, timeout: int = 420) -> None:
    adb("wait-for-device", serial=serial)
    deadline = time.time() + timeout
    while time.time() < deadline:
        out = adb("shell", "getprop sys.boot_completed", serial=serial, check=False)
        if out.strip() == "1":
            return
        time.sleep(5)
    raise SystemExit("device did not report sys.boot_completed=1 in time")


def verify(serial: str | None) -> int:
    print("\n=== module log ===")
    print(root_shell("cat /data/adb/mtg_gapps.log", serial, check=False).strip())

    print("\n=== overlay mounts (init namespace) ===")
    print(root_shell("grep overlay /proc/1/mountinfo", serial, check=False).strip() or "(none)")

    print("\n=== payload ===")
    print(root_shell("ls /product/priv-app/PrebuiltGmsCore", serial, check=False).strip())

    # NOTE: no quotes/pipes inside the su -c script - everything is filtered host side,
    # because nested quoting through `adb shell "su -c '...'"` is fragile.
    print("\n=== google packages ===")
    raw_pkgs = root_shell("pm list packages", serial, check=False)
    packages = {line.strip().split(":", 1)[-1] for line in raw_pkgs.splitlines() if ":" in line}
    wanted = [
        "com.google.android.gms",
        "com.android.vending",
        "com.google.android.gsf",
        "com.google.android.setupwizard",
        "com.google.android.googlequicksearchbox",
    ]
    for pkg in wanted:
        print(f"  {pkg}: {'installed' if pkg in packages else 'MISSING'}")

    print("\n=== key package details ===")
    for pkg in ("com.google.android.gms", "com.android.vending", "com.google.android.gsf"):
        dump = root_shell(f"dumpsys package {pkg}", serial, check=False)
        interesting = [
            line.strip()
            for line in dump.splitlines()
            if "codePath" in line or "versionName" in line
        ][:2]
        print(f"  {pkg}: {' | '.join(interesting) if interesting else 'NOT INSTALLED'}")

    print("\n=== play store launch ===")
    print(
        root_shell(
            "am start -W -n com.android.vending/com.android.vending.AssetBrowserActivity",
            serial,
            check=False,
        ).strip()
    )

    ok = all(p in packages for p in ("com.google.android.gms", "com.android.vending"))
    print("\nRESULT:", "OK" if ok else "FAILED")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", type=Path, nargs="?", help="module zip to install")
    ap.add_argument("--serial")
    ap.add_argument("--no-reboot", action="store_true")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    if not args.verify_only:
        if args.zip is None:
            raise SystemExit("module zip is required (or use --verify-only)")
        if not args.zip.is_file():
            raise SystemExit(f"module zip not found: {args.zip}")
        print(f">> pushing {args.zip} ({args.zip.stat().st_size / 1048576:.1f} MB)")
        adb("push", str(args.zip), REMOTE_ZIP, serial=args.serial)

        print(">> installing via ksud")
        out = root_shell(f"/data/adb/ksud module install {REMOTE_ZIP}", args.serial)
        print(out.strip()[-800:])
        if "installed successfully" not in out:
            raise SystemExit("ksud did not report a successful install")

    if not args.verify_only and not args.no_reboot:
        print(">> rebooting")
        adb("reboot", serial=args.serial, check=False)
        time.sleep(20)
        print(">> waiting for boot")
        wait_for_boot(args.serial)
        time.sleep(20)

    return verify(args.serial)


if __name__ == "__main__":
    sys.exit(main())
