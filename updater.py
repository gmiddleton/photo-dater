"""Checking for, downloading and installing new versions of Photo Dater.

The app asks GitHub for the latest release of gmiddleton/photo-dater (one small request, nothing about
your photos is sent). If it's newer, the window shows a banner; "Update now" downloads the installer for
this computer, checks its SHA-256 fingerprint against the one GitHub publishes, and installs it:

- Linux (installed from the .deb): `apt-get install` of the new .deb, with the system's password prompt
  (pkexec). Then Photo Dater can restart into the new version.
- macOS (the .app): the new app replaces the installed one once Photo Dater has quit, then reopens.
- Windows (installed with the setup program): the new setup program runs silently once Photo Dater has
  quit, installs over the old version and reopens it. It installs for this user only, so it needs no
  administrator password.

Set PHOTO_DATER_UPDATE_URL to point the check at another releases URL (used by the tests).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REPO = "gmiddleton/photo-dater"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"
LINUX_INSTALL_DIR = Path("/usr/lib/photo-dater")


@dataclass
class Update:
    version: str        # e.g. "1.7.0"
    page_url: str       # the release page ("What's new")
    asset_name: str     # installer for this computer
    asset_url: str
    size: int
    sha256: str         # from GitHub's asset digest; "" if GitHub didn't give one


def parse_version(v: str) -> tuple[int, ...]:
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def how_installed() -> str:
    """'deb' (Linux package), 'mac-app' (the macOS app bundle), 'windows-app' (installed by the Windows
    setup program) or 'source' (running from a copy of the code)."""
    if IS_MAC and getattr(sys, "frozen", False):
        return "mac-app"
    if IS_WINDOWS and getattr(sys, "frozen", False):
        return "windows-app"
    here = Path(__file__).resolve().parent
    if sys.platform.startswith("linux") and here == LINUX_INSTALL_DIR:
        return "deb"
    return "source"


def can_install() -> bool:
    """Can "Update now" install the new version by itself here? (Otherwise we just link to the download.)"""
    kind = how_installed()
    if kind == "deb":
        return bool(shutil.which("apt-get")) and (os.geteuid() == 0 or bool(shutil.which("pkexec")))
    return kind in ("mac-app", "windows-app")


def asset_suffix() -> str:
    """How this computer's installer is named in a release: PhotoDater-1.9.0-mac.dmg and so on."""
    return "-mac.dmg" if IS_MAC else "-windows-setup.exe" if IS_WINDOWS else "_all.deb"


def check(current: str, timeout: float = 6.0) -> Update | None:
    """The newer release for this computer, or None (up to date, offline, or nothing to install)."""
    url = os.environ.get("PHOTO_DATER_UPDATE_URL", LATEST_URL)
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": f"photo-dater/{current}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:   # errors are handled by the caller
        rel = json.load(r)
    latest = rel.get("tag_name", "")
    if rel.get("draft") or rel.get("prerelease") or parse_version(latest) <= parse_version(current):
        return None
    want = asset_suffix()
    for a in rel.get("assets", []):
        if a.get("name", "").endswith(want):
            digest = a.get("digest") or ""
            return Update(latest.lstrip("v"), rel.get("html_url", ""), a["name"], a["browser_download_url"],
                          int(a.get("size") or 0), digest.split(":", 1)[1] if digest.startswith("sha256:") else "")
    return None


def download(update: Update, progress=None) -> Path:
    """Download the installer into a new temporary folder and check its fingerprint. Returns the file."""
    folder = Path(tempfile.mkdtemp(prefix="photo-dater-update-"))
    folder.chmod(0o755)   # apt reads the .deb as its own unprivileged user
    path = folder / update.asset_name
    req = urllib.request.Request(update.asset_url, headers={"User-Agent": "photo-dater-updater"})
    h = hashlib.sha256()
    done = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as out:
        total = int(r.headers.get("Content-Length") or update.size or 0)
        while True:
            block = r.read(256 * 1024)
            if not block:
                break
            out.write(block)
            h.update(block)
            done += len(block)
            if progress:
                progress(done, total)
    path.chmod(0o644)
    if update.size and done != update.size:
        raise RuntimeError(f"the download was incomplete ({done} of {update.size} bytes)")
    if update.sha256 and h.hexdigest() != update.sha256.lower():
        raise RuntimeError("the downloaded file's fingerprint doesn't match the one GitHub published")
    return path


def install_deb(deb: Path) -> None:
    """Install a downloaded .deb with apt (asks for the password with the system's prompt)."""
    cmd = ["apt-get", "install", "-y", "--allow-downgrades", str(deb)]
    if os.geteuid() != 0:
        cmd = ["pkexec", *cmd]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if r.returncode in (126, 127) and "pkexec" in cmd[0]:
            raise RuntimeError("the password prompt was cancelled")
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout) else
                           f"apt-get exited with {r.returncode}")


def current_app_bundle() -> Path | None:
    """The installed 'Photo Dater.app' we're running from (macOS app only)."""
    exe = Path(sys.executable).resolve()
    for p in exe.parents:
        if p.suffix == ".app":
            return p
    return None


def prepare_mac(dmg: Path, target_app: Path) -> Path:
    """Copy the new app out of the .dmg next to the installed one, ready to swap in. Returns the new copy."""
    if not os.access(target_app.parent, os.W_OK):
        raise RuntimeError(f"no permission to change {target_app.parent} - drag the new app there yourself")
    mount = Path(tempfile.mkdtemp(prefix="photo-dater-dmg-"))
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-quiet", "-mountpoint", str(mount), str(dmg)],
                   check=True, capture_output=True)
    try:
        apps = list(mount.glob("*.app"))
        if not apps:
            raise RuntimeError("the downloaded .dmg doesn't contain the app")
        staged = target_app.with_name(target_app.stem + " (new).app")
        if staged.exists():
            shutil.rmtree(staged)
        subprocess.run(["ditto", str(apps[0]), str(staged)], check=True, capture_output=True)
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], capture_output=True)
    subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(staged)], capture_output=True)
    return staged


def swap_mac(staged: Path, target_app: Path, wait_pid: int | None, relaunch: bool = True) -> None:
    """Replace target_app with staged once wait_pid has exited, then (optionally) reopen it.
    Runs in a small detached shell so it can finish after Photo Dater quits."""
    script = f'''
while [ -n "{wait_pid or ''}" ] && kill -0 {wait_pid or 0} 2>/dev/null; do sleep 0.3; done
old="{target_app}.old-$$"
mv "{target_app}" "$old" && mv "{staged}" "{target_app}" && rm -rf "$old" || {{ [ -e "$old" ] && mv "$old" "{target_app}"; }}
{'open "' + str(target_app) + '"' if relaunch else ''}
'''
    subprocess.Popen(["/bin/sh", "-c", script], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_windows_installer(setup: Path, wait_pid: int | None, relaunch: bool = True) -> subprocess.Popen:
    """Run the downloaded Windows setup program silently once wait_pid has exited. It installs over the
    installed version (in the same folder) and, with relaunch, opens Photo Dater again afterwards.
    Runs from a hidden PowerShell so it can finish after Photo Dater quits; returns that process."""
    def quote(text) -> str:
        return "'" + str(text).replace("'", "''") + "'"
    options = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", *(["/relaunch=1"] if relaunch else [])]
    script = (f"Wait-Process -Id {int(wait_pid)} -ErrorAction SilentlyContinue; " if wait_pid else "") + \
        f"Start-Process -Wait -FilePath {quote(setup)} -ArgumentList {quote(' '.join(options))}"
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                            creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def restart_command() -> list[str]:
    if how_installed() == "deb":
        return ["/usr/bin/photo-dater"]
    return [sys.executable, *([] if getattr(sys, "frozen", False) else [str(Path(__file__).with_name("photo_dater.py"))])]
