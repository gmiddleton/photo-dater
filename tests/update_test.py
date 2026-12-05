#!/usr/bin/env python3
"""Tests for the updater, without touching the real GitHub releases.

    python3 tests/update_test.py                      # version checks, release parsing, download + fingerprint
    sudo python3 tests/update_test.py --deb NEW.deb   # also: really upgrade the installed .deb to NEW.deb
                                                      #   (NEW.deb must have a higher version; Linux, as root)
    python3 tests/update_test.py --mac-app APP --dmg NEW.dmg
                                                      # also: swap NEW.dmg's app in over a copy of APP (macOS)
    python tests/update_test.py --windows-setup OLD.exe --windows-new NEW.exe
                                                      # also: install OLD.exe, upgrade it to NEW.exe with the
                                                      #   updater, then uninstall it (Windows)

A fake "latest release" is written to a temporary file and the updater is pointed at it with
PHOTO_DATER_UPDATE_URL. Exits non-zero on any failure.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # print ✓ and photo names on Windows consoles too
failures = []


def check(what, ok):
    print(("PASS  " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        failures.append(what)


def fake_release(folder: Path, version: str, files: dict[str, Path]) -> str:
    """Write a GitHub-style 'latest release' JSON describing files; return its file:// URL."""
    assets = []
    for name, path in files.items():
        data = path.read_bytes()
        assets.append({"name": name, "size": len(data), "browser_download_url": path.resolve().as_uri(),
                       "digest": "sha256:" + hashlib.sha256(data).hexdigest()})
    rel = {"tag_name": f"v{version}", "draft": False, "prerelease": False,
           "html_url": f"https://github.com/gmiddleton/photo-dater/releases/tag/v{version}", "assets": assets}
    p = folder / f"release-{version}.json"
    p.write_text(json.dumps(rel))
    return p.resolve().as_uri()


def basics(updater, tmp: Path):
    check("versions compare as numbers (1.10.0 > 1.9.9)",
          updater.parse_version("v1.10.0") > updater.parse_version("1.9.9"))
    payload = tmp / "payload.bin"
    payload.write_bytes(os.urandom(200_000))
    names = {"PhotoDater-99.0.0-mac.dmg", "photo-dater_99.0.0_all.deb", "PhotoDater-99.0.0-windows-setup.exe"}
    name = next(n for n in names if n.endswith(updater.asset_suffix()))
    os.environ["PHOTO_DATER_UPDATE_URL"] = fake_release(tmp, "99.0.0", {n: payload for n in sorted(names)})
    u = updater.check("1.7.0")
    check("a newer release is offered, with this computer's installer",
          bool(u) and u.version == "99.0.0" and u.asset_name == name and len(u.sha256) == 64)
    check("no update is offered when already up to date", updater.check("99.0.0") is None)
    check("no update is offered for an older release", updater.check("100.0.0") is None)
    got = updater.download(u)
    check("download keeps the file intact", got.read_bytes() == payload.read_bytes())
    u.sha256 = "0" * 64
    try:
        updater.download(u)
        check("a download with the wrong fingerprint is rejected", False)
    except RuntimeError as e:
        check("a download with the wrong fingerprint is rejected", "fingerprint" in str(e))
    os.environ["PHOTO_DATER_UPDATE_URL"] = (tmp / "missing.json").resolve().as_uri()
    try:
        updater.check("1.7.0")
        check("an unreachable update server raises (the app then stays quiet)", False)
    except Exception:  # noqa: BLE001
        check("an unreachable update server raises (the app then stays quiet)", True)


def deb_upgrade(new_deb: Path, tmp: Path):
    """Really upgrade the installed package with the installed updater (needs root)."""
    def installed():
        return subprocess.run(["dpkg-query", "-W", "-f", "${Version}", "photo-dater"],
                              capture_output=True, text=True).stdout.strip()
    before = installed()
    version = new_deb.name.split("_")[1]
    url = fake_release(tmp, version, {new_deb.name: new_deb})
    code = ("import sys; sys.path.insert(0, '/usr/lib/photo-dater'); import updater, photo_dater as c; "
            "assert updater.how_installed() == 'deb', updater.how_installed(); "
            "assert updater.can_install(); u = updater.check(c.__version__); assert u, 'no update offered'; "
            "updater.install_deb(updater.download(u)); print('installed', u.version)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env={**os.environ, "PHOTO_DATER_UPDATE_URL": url})
    print(r.stdout.strip(), r.stderr.strip()[-400:])
    after = installed()
    check(f"installed .deb upgraded by the updater ({before} -> {after})", r.returncode == 0 and after == version)
    v = subprocess.run(["photo-dater", "--version"], capture_output=True, text=True).stdout
    check("the upgraded app runs and reports the new version", f"photo-dater {version}" in v)


def mac_swap(app: Path, dmg: Path, tmp: Path, updater):
    """Install a copy of the app, then let the updater replace it with the app from dmg."""
    target = tmp / "Applications" / "Photo Dater.app"
    target.parent.mkdir()
    subprocess.run(["ditto", str(app), str(target)], check=True)
    (target / "Contents" / "OLD-COPY-MARKER").write_text("old")
    staged = updater.prepare_mac(dmg, target)
    check("new app copied out of the .dmg next to the installed one", (staged / "Contents" / "MacOS").is_dir())
    updater.swap_mac(staged, target, wait_pid=None, relaunch=False)
    for _ in range(100):
        if not staged.exists() and not (target / "Contents" / "OLD-COPY-MARKER").exists():
            break
        time.sleep(0.3)
    check("the installed app was replaced by the new one",
          target.is_dir() and not staged.exists() and not (target / "Contents" / "OLD-COPY-MARKER").exists())
    v = subprocess.run([str(target / "Contents" / "MacOS" / "Photo Dater"), "--version"],
                       capture_output=True, text=True).stdout
    check("the replaced app runs", v.startswith("photo-dater "))
    check("nothing left behind next to it", sorted(p.name for p in target.parent.iterdir()) == ["Photo Dater.app"])


def windows_upgrade(old_setup: Path, new_setup: Path, tmp: Path, updater):
    """Install old_setup in a folder of its own, let the updater upgrade it to new_setup, then uninstall."""
    target = tmp / "Programs" / "PhotoDater"   # no space: simpler to pass as /DIR=
    quiet = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    subprocess.run([str(old_setup), *quiet, f"/DIR={target}"], check=True, timeout=300)
    cli = target / "photo-dater.exe"

    def version():
        return subprocess.run([str(cli), "--version"], capture_output=True, text=True, timeout=60).stdout

    old = version()
    check(f"the setup program installed the app ({old.strip()})",
          old.startswith("photo-dater ") and (target / "Photo Dater.exe").is_file())
    new_version = new_setup.name.split("-")[1]
    os.environ["PHOTO_DATER_UPDATE_URL"] = fake_release(tmp, new_version, {new_setup.name: new_setup})
    u = updater.check(old.split()[1])
    check("the newer setup program is offered", bool(u) and u.asset_name == new_setup.name)
    proc = updater.run_windows_installer(updater.download(u), wait_pid=None, relaunch=False)
    proc.wait(timeout=300)
    check(f"the updater upgraded it in place ({version().strip()})", version().startswith(f"photo-dater {new_version}"))
    check("only the new version's program files are there", len(list(target.glob("unins*.exe"))) == 1)
    uninstaller = target / "unins000.exe"
    subprocess.run([str(uninstaller), *quiet], timeout=300)
    for _ in range(120):   # the uninstaller hands over to a copy of itself and returns at once
        if not (target / "Photo Dater.exe").exists():
            break
        time.sleep(0.5)
    check("the uninstaller removed it", not (target / "Photo Dater.exe").exists() and not cli.exists())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deb", type=Path, help="newer .deb to upgrade the installed package to (needs root)")
    ap.add_argument("--mac-app", type=Path, help="built Photo Dater.app to install a copy of")
    ap.add_argument("--dmg", type=Path, help=".dmg whose app should replace that copy")
    ap.add_argument("--windows-setup", type=Path, help="Windows setup program to install first")
    ap.add_argument("--windows-new", type=Path, help="newer Windows setup program to upgrade to")
    args = ap.parse_args()
    sys.path.insert(0, str(ROOT))
    import updater
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        basics(updater, tmp)
        if args.deb:
            deb_upgrade(args.deb.resolve(), tmp)
        if args.mac_app and args.dmg:
            mac_swap(args.mac_app.resolve(), args.dmg.resolve(), tmp, updater)
        if args.windows_setup and args.windows_new:
            windows_upgrade(args.windows_setup.resolve(), args.windows_new.resolve(), tmp, updater)
    shutil.rmtree(Path(tempfile.gettempdir()) / "photo-dater-update-test", ignore_errors=True)
    print(f"\n{'ALL PASSED' if not failures else str(len(failures)) + ' FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
