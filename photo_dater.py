#!/usr/bin/env python3
"""
photo_dater - write "date taken" metadata into photos based on their filenames.

Many photos (scans, old exports, copies off a NAS) have no EXIF date, but the
filename says when they were taken, e.g.

    1998 Christmas at home.jpg      -> 1998   (year only)
    2004-07 Cornwall 012.jpg        -> 2004-07
    IMG_20150612_143201.jpg         -> 2015-06-12 14:32:01
    2011.08.03 beach.heic           -> 2011-08-03

This script finds the date in each filename and writes it into the photo's
metadata with ExifTool, so Google Photos, Apple Photos, Synology Photos,
Lightroom, Windows etc. sort them correctly.

Nothing is written until you confirm (or pass --apply).

Requires: Python 3.8+ and ExifTool (https://exiftool.org). The macOS app has
ExifTool built in.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Raise for every fix (1.4.2) or new feature (1.5.0) - see CLAUDE.md. Keep this line exactly
# in this form: build-deb.sh, mac/PhotoDater.spec and mac/build-mac.sh read the number from it.
__version__ = "1.4.1"
try:  # the build scripts record which git commit a package was built from
    from _build_info import BUILD as __build__
except ImportError:
    __build__ = ""


def version_string() -> str:
    return __version__ + (f" (build {__build__})" if __build__ else "")
IS_MAC = sys.platform == "darwin"

PHOTO_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".heic", ".heif", ".png", ".tif", ".tiff",
    ".webp", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2",
    ".raf", ".pef", ".srw",
}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".3gp"}

# Folders to never descend into (NAS thumbnail/recycle folders, hidden dirs).
SKIP_DIR_PREFIXES = ("@", ".", "#recycle", "$RECYCLE")

MIN_YEAR = 1826   # the earliest surviving photograph; old family photos and scans are welcome
MAX_YEAR = dt.date.today().year

# Camera file-number prefixes: "IMG_1998.jpg" is shot #1998, not the year 1998.
CAMERA_COUNTER = re.compile(
    r"(?:^|[^A-Za-z])(?:IMG|IMGP|DSC|DSCN|DSCF|PICT|PIC|MVI|MG|CIMG|DCP|SAM|GOPR|GH\d\d|DJI|P)[_\-]?$",
    re.IGNORECASE,
)

SEP = r"[-_. ]?"
# Full date + time:  20150612_143201, 2015-06-12 14.32.01
RE_DATETIME = re.compile(
    rf"(?<!\d)(?P<y>(?:18|19|20)\d\d){SEP}(?P<m>[01]\d){SEP}(?P<d>[0-3]\d)"
    rf"[-_. T]?(?P<H>[0-2]\d)[-_.:h]?(?P<M>[0-5]\d)[-_.:m]?(?P<S>[0-5]\d)(?!\d)"
)
# Full date:  20150612, 2015-06-12, 2015_06_12, 2015.06.12
RE_DATE = re.compile(
    rf"(?<!\d)(?P<y>(?:18|19|20)\d\d){SEP}(?P<m>[01]\d){SEP}(?P<d>[0-3]\d)(?!\d)"
)
# Year + month: 2004-07, 2004_07 (separator required, else "200407" is ambiguous)
RE_YEAR_MONTH = re.compile(r"(?<!\d)(?P<y>(?:18|19|20)\d\d)[-_.](?P<m>[01]\d)(?!\d)")
# Year on its own (1880), or a decade (1880s, 1880's)
RE_YEAR = re.compile(r"(?<!\d)(?P<y>(?:18|19|20)\d\d)(?!\d)")
RE_DECADE_SUFFIX = re.compile(r"'?s(?![a-z])", re.IGNORECASE)


@dataclass
class Found:
    when: dt.datetime
    precision: str  # "second", "day", "month", "year", "decade"
    source: str     # the text it came from


def _valid(y, m=1, d=1, H=0, M=0, S=0) -> dt.datetime | None:
    try:
        when = dt.datetime(int(y), int(m), int(d), int(H), int(M), int(S))
    except ValueError:
        return None
    if not (MIN_YEAR <= when.year <= MAX_YEAR):
        return None
    return when


def parse_date(text: str, default_month: int, default_day: int) -> tuple[Found | None, str]:
    """Return (Found, "") or (None, reason)."""
    for m in RE_DATETIME.finditer(text):
        g = m.groupdict()
        when = _valid(g["y"], g["m"], g["d"], g["H"], g["M"], g["S"])
        if when:
            return Found(when, "second", m.group(0)), ""
    for m in RE_DATE.finditer(text):
        when = _valid(m["y"], m["m"], m["d"])
        if when:
            return Found(when, "day", m.group(0)), ""
    for m in RE_YEAR_MONTH.finditer(text):
        when = _valid(m["y"], m["m"], default_day)
        if when:
            return Found(when, "month", m.group(0)), ""

    years, decades, counters = [], set(), 0
    for m in RE_YEAR.finditer(text):
        if CAMERA_COUNTER.search(text[: m.start()]):
            counters += 1
            continue  # IMG_1998 etc.
        if _valid(m["y"]):
            years.append(m["y"])
            if m["y"].endswith("0") and RE_DECADE_SUFFIX.match(text, m.end()):
                decades.add(m["y"])   # "1880s": the decade, written as its first year
    distinct = sorted(set(years))
    if len(distinct) == 1:
        y = distinct[0]
        if y in decades:
            return Found(_valid(y, default_month, default_day), "decade", f"{y}s"), ""
        return Found(_valid(y, default_month, default_day), "year", y), ""
    if len(distinct) > 1:
        return None, f"ambiguous: several years ({', '.join(distinct)})"
    if counters:
        return None, "number looks like a camera file number, not a year"
    return None, "no date in the name"


def iter_files(root: Path, include_videos: bool):
    exts = PHOTO_EXTS | (VIDEO_EXTS if include_videos else set())
    if root.is_file():
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(SKIP_DIR_PREFIXES))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            if Path(name).suffix.lower() in exts:
                yield Path(dirpath) / name


# ---------------------------------------------------------------------------
# Reading the dates a photo already has
# ---------------------------------------------------------------------------

# Tags that mean "this photo already knows when it was taken". Keys are ExifTool's
# group-0 names as returned with -G0. (ModifyDate is not here: it's an edit date.)
EXISTING_DATE_TAGS = {
    "EXIF:DateTimeOriginal": "EXIF:DateTimeOriginal",
    "EXIF:CreateDate": "EXIF:CreateDate",
    "XMP-exif:DateTimeOriginal": "XMP:DateTimeOriginal",
    "XMP-photoshop:DateCreated": "XMP:DateCreated",
    "XMP-xmp:CreateDate": "XMP:CreateDate",
    "IPTC:DateCreated": "IPTC:DateCreated",
    "PNG:CreationTime": "PNG:CreationTime",
    "QuickTime:CreateDate": "QuickTime:CreateDate",
}
EXTRA_READ = {"EXIF:ModifyDate": "EXIF:ModifyDate", "IPTC:TimeCreated": "IPTC:TimeCreated",
              "File:FileModifyDate": "File:FileModifyDate"}

# File types ExifTool reports for the formats we handle (anything else = damaged/mislabelled).
KNOWN_TYPES = {"JPEG", "HEIC", "HEIF", "PNG", "TIFF", "WEBP", "DNG", "CR2", "CR3", "NEF",
               "ARW", "ORF", "RW2", "RAF", "PEF", "SRW", "MP4", "MOV", "M4V", "3GP"}


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i: i + n]


def _is_set(val) -> bool:
    val = str(val).strip()
    return bool(val) and not val.startswith("0000")


def read_metadata(files: list[Path], exiftool: str) -> dict[str, dict | None]:
    """Read the date tags of each file (one ExifTool call per 500 files).

    Returns {normalised path: {group0-key: value}}, or None for files whose
    metadata can't be read (those are always skipped, to be safe).
    """
    result: dict[str, dict | None] = {}
    wanted = list(EXISTING_DATE_TAGS) + list(EXTRA_READ)
    for chunk in _chunks(files, 500):
        cmd = [*exiftool, "-json", "-G0", "-q", "-q", "-charset", "filename=utf8", "-File:FileType"]
        cmd += [f"-{t}" for t in wanted] + ["--"] + [str(f) for f in chunk]
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        try:
            rows = json.loads(out.stdout or "[]")
        except json.JSONDecodeError:
            rows = []
        for row in rows:
            path = os.path.normpath(row.pop("SourceFile", ""))
            if "Error" in row or row.get("File:FileType") not in KNOWN_TYPES:
                result[path] = None
            else:
                result[path] = {k: str(v) for k, v in row.items() if _is_set(v)}
        for f in chunk:
            result.setdefault(os.path.normpath(str(f)), None)
    return result


def existing_date(tags: dict) -> tuple[str, str]:
    """The capture date a photo already has: (value, tag) or ("", "")."""
    for key in EXISTING_DATE_TAGS.values():
        if key in tags:
            return tags[key], key
    return "", ""


def _date_parts(value: str) -> tuple[int, ...]:
    m = re.match(r"\s*(\d{4})(?:[:\-](\d\d))?(?:[:\-](\d\d))?", value or "")
    return tuple(int(x) for x in m.groups() if x) if m else ()


def matches_name(existing: str, found: Found) -> bool:
    """Does an existing date agree with the date in the filename (at the name's precision)?"""
    have = _date_parts(existing)
    if not have:
        return True
    w = found.when
    if found.precision == "decade":   # any date in the 1880s matches "1880s"
        return have[0] // 10 == w.year // 10
    want = {"year": (w.year,), "month": (w.year, w.month)}.get(found.precision, (w.year, w.month, w.day))
    n = min(len(have), len(want))
    return have[:n] == want[:n]


def nice_date(value: str) -> str:
    """'2009:12:25 10:00:00+01:00' -> '2009-12-25 10:00' for display."""
    p = _date_parts(value)
    if not p:
        return value
    s = "-".join(f"{x:02d}" if i else str(x) for i, x in enumerate(p))
    t = re.search(r"\d\d:\d\d(?::\d\d)?", value[10:] if len(value) > 10 else "")
    return f"{s} {t.group(0)[:5]}" if t and len(p) == 3 else s


# ---------------------------------------------------------------------------
# What gets written
# ---------------------------------------------------------------------------

def xmp_date(f: Found) -> str:
    """XMP allows partial dates, so record the real precision there."""
    w = f.when
    return {"decade": f"{w:%Y}", "year": f"{w:%Y}", "month": f"{w:%Y:%m}", "day": f"{w:%Y:%m:%d}",
            "second": f"{w:%Y:%m:%d %H:%M:%S}"}[f.precision]


def _value(kind: str, f: Found) -> str:
    w = f.when
    return {"exif": f"{w:%Y:%m:%d %H:%M:%S}", "xmp": xmp_date(f),
            "iptcdate": f"{w:%Y:%m:%d}", "iptctime": f"{w:%H:%M:%S}"}[kind]


# Always written: (tag, -G0 key, label, value kind, keep an existing value even when redoing)
WRITE_TAGS = [
    ("EXIF:DateTimeOriginal", "EXIF:DateTimeOriginal", "EXIF DateTimeOriginal (date taken)", "exif", False),
    ("EXIF:CreateDate", "EXIF:CreateDate", "EXIF CreateDate", "exif", False),
    ("EXIF:ModifyDate", "EXIF:ModifyDate", "EXIF ModifyDate (last edited)", "exif", True),
    ("XMP-photoshop:DateCreated", "XMP:DateCreated", "XMP DateCreated", "xmp", False),
    ("XMP-xmp:CreateDate", "XMP:CreateDate", "XMP CreateDate", "exif", False),
]
# When redoing, these are also replaced if the photo has them, so no old date is left behind.
REDO_EXTRA_TAGS = [
    ("XMP-exif:DateTimeOriginal", "XMP:DateTimeOriginal", "XMP DateTimeOriginal", "exif"),
    ("IPTC:DateCreated", "IPTC:DateCreated", "IPTC DateCreated", "iptcdate"),
    ("IPTC:TimeCreated", "IPTC:TimeCreated", "IPTC TimeCreated", "iptctime"),
    ("PNG:CreationTime", "PNG:CreationTime", "PNG CreationTime", "exif"),
    ("QuickTime:CreateDate", "QuickTime:CreateDate", "QuickTime CreateDate", "exif"),
]


@dataclass
class Change:
    label: str
    tag: str | None      # ExifTool tag to write; None for the backup line
    old: str
    new: str | None      # None = left as it is
    guarded: bool        # True = only write if the tag is still empty (safety net)
    key: str = ""        # how ExifTool reports the tag when reading it back (-G0), for checking


def describe_changes(row: dict, set_file_time: bool, backup: bool) -> list[Change]:
    """Exactly what writing will do to one file. The writer uses this same list."""
    found: Found | None = row.get("_found")
    if not found or row["action"] not in ("will write", "will redo", "written", "redone", "FAILED"):
        return []
    redo = row["action"] in ("will redo", "redone") or (row["action"] == "FAILED" and row.get("existing"))
    tags = row.get("_tags") or {}
    out = []
    for tag, key, label, kind, keep in WRITE_TAGS:
        old = tags.get(key, "")
        if old and (keep or not redo):
            out.append(Change(label, tag, old, None, True, key))
        else:
            out.append(Change(label, tag, old, _value(kind, found), not old, key))
    if redo:
        for tag, key, label, kind in REDO_EXTRA_TAGS:
            if key in tags:
                out.append(Change(label, tag, tags[key], _value(kind, found), False, key))
    if set_file_time:
        old_ft = tags.get("File:FileModifyDate", "")[:19]
        if found.when.year < 1902:
            # File timestamps can't go back that far on many systems (they get clamped to Dec 1901),
            # so leave it rather than write a wrong date. The photo's own dates above are still set.
            out.append(Change("File modified time (can't be set before 1902)", "FileModifyDate",
                              old_ft, None, True, "File:FileModifyDate"))
        else:
            out.append(Change("File modified time", "FileModifyDate", old_ft, _value("exif", found), False,
                              "File:FileModifyDate"))
    if backup:
        out.append(Change("Backup copy", None, "", Path(row["file"]).name + "_original", False))
    return out


def format_changes(changes: list[Change]) -> list[str]:
    lines = []
    for c in changes:
        if c.tag is None:
            lines.append(f"{c.label:<36}  saved as {c.new}")
        elif c.new is None:
            lines.append(f"{c.label:<36}  {c.old}  (already set - kept)")
        elif c.old:
            lines.append(f"{c.label:<36}  {c.old:<20} ->  {c.new}   (replaced)")
        else:
            lines.append(f"{c.label:<36}  {'(empty)':<20} ->  {c.new}")
    return lines


def _write_args(changes: list[Change]) -> list[str]:
    args = []
    for c in changes:
        if c.tag is None or c.new is None:
            continue
        if c.guarded:
            args.append(f"-{c.tag}-=")   # "-TAG-=" then "-TAG=v": only writes if TAG is empty
        args.append(f"-{c.tag}={c.new}")
    return args


def jobs_from_rows(rows: list[dict], set_file_time: bool) -> list[tuple[str, list[Change]]]:
    return [(r["file"], describe_changes(r, set_file_time, backup=False))
            for r in rows if r["action"] in ("will write", "will redo")]


def write_dates(jobs: list[tuple[str, list[Change]]], exiftool: str, backup: bool,
                progress=None) -> tuple[int, list[tuple[str, str]]]:
    """Apply the changes. Files needing identical changes share one ExifTool call.

    Returns (number written, [(path, error message), ...]).
    """
    groups: dict[tuple, list[str]] = {}
    for path, changes in jobs:
        groups.setdefault(tuple(_write_args(changes)), []).append(path)

    ok, errors, done, total = 0, [], 0, len(jobs)
    for args, paths in groups.items():
        for chunk in _chunks(paths, 200):
            cmd = [*exiftool, "-q", "-m", "-charset", "filename=utf8", "-P", *args]
            if not backup:
                cmd.append("-overwrite_original")
            cmd.append("--")
            res = subprocess.run(cmd + list(chunk), capture_output=True, text=True, encoding="utf-8")
            if res.returncode == 0:
                ok += len(chunk)
            else:  # retry one by one so one bad file doesn't sink the batch
                for p in chunk:
                    r = subprocess.run(cmd + [p], capture_output=True, text=True, encoding="utf-8")
                    if r.returncode == 0:
                        ok += 1
                    else:
                        errors.append((p, (r.stderr or r.stdout).strip() or "unknown error"))
            done += len(chunk)
            if progress:
                progress(done, total)
    return ok, errors


# ---------------------------------------------------------------------------
# Planning (shared by the command line and the desktop app)
# ---------------------------------------------------------------------------

@dataclass
class Options:
    use_folder_names: bool = False
    default_month: int = 1
    default_day: int = 1
    default_time: dt.time = dt.time(12, 0, 0)
    include_videos: bool = False
    redo: str = "none"   # "none", "mismatched" or "all": which already-dated photos to re-date


def find_exiftool(name: str = "exiftool") -> list[str] | None:
    """The command that runs ExifTool, as a list (e.g. ["exiftool"] or ["/usr/bin/perl", ".../exiftool"]).

    Looks, in order, for: an explicit path or $PHOTO_DATER_EXIFTOOL, the copy bundled inside the
    macOS app, ExifTool on the PATH, then the usual Homebrew/MacPorts locations (an app started
    from Finder doesn't get the shell's PATH).
    """
    def runnable(path: Path) -> list[str] | None:
        if not path.is_file():
            return None
        if os.access(path, os.X_OK):
            return [str(path)]
        perl = shutil.which("perl") or "/usr/bin/perl"   # ExifTool is a Perl script
        return [perl, str(path)] if Path(perl).exists() else None

    for candidate in (os.environ.get("PHOTO_DATER_EXIFTOOL"), name if name != "exiftool" else None):
        if candidate:
            found = runnable(Path(candidate)) or ([shutil.which(candidate)] if shutil.which(candidate) else None)
            if found:
                return found
    bundle = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    bundled = runnable(bundle / "exiftool" / "exiftool")
    if bundled:
        return bundled
    if shutil.which("exiftool"):
        return [shutil.which("exiftool")]
    for p in ("/opt/homebrew/bin/exiftool", "/usr/local/bin/exiftool", "/opt/local/bin/exiftool"):
        if Path(p).is_file():
            return [p]
    return None


def install_exiftool_hint() -> str:
    if IS_MAC:
        return "Install it with 'brew install exiftool', or from https://exiftool.org"
    return "Install it with 'sudo apt install libimage-exiftool-perl'"


def date_from_name(path: Path, root: Path, opts: Options) -> tuple[Found | None, str, str]:
    """(Found, where, reason) from the filename, or the folder names if allowed."""
    found, reason = parse_date(path.stem, opts.default_month, opts.default_day)
    where = "filename"
    if not found and opts.use_folder_names:
        for parent in path.relative_to(root).parents if path != root else []:
            if str(parent) == ".":
                break
            f2, _ = parse_date(parent.name, opts.default_month, opts.default_day)
            if f2:
                found, where, reason = f2, f"folder '{parent.name}'", ""
                break
    if found and found.precision != "second":
        t = opts.default_time
        found.when = found.when.replace(hour=t.hour, minute=t.minute, second=t.second)
    return found, where, reason


def set_new_date(row: dict, found: Found | None, source: str) -> None:
    """Record the date a row will get ('' source clears it)."""
    row["_found"] = found
    row["date"] = found.when.strftime("%Y-%m-%d %H:%M:%S") if found else ""
    row["precision"] = found.precision if found else ""
    row["from"] = source if found else ""


def plan(folder: Path, opts: Options, exiftool: str, progress=None):
    """Work out what to do with every photo under folder. Changes nothing.

    Returns (rows, counts). Each row's "action" is one of:
      will write    - no date yet; will get the date from its name
      skipped       - no date yet, and none can be worked out (or unreadable)
      already dated - has a date; left alone
      will redo     - has a date that will be REPLACED (only with opts.redo)
    """
    if progress:
        progress("Finding photos ...", 0, 0)
    files = list(iter_files(folder, opts.include_videos))
    meta: dict[str, dict | None] = {}
    for i, chunk in enumerate(_chunks(files, 500)):
        if progress:
            progress("Reading existing dates ...", i * 500, len(files))
        meta.update(read_metadata(chunk, exiftool))

    root = folder if folder.is_dir() else folder.parent
    rows = []
    for path in files:
        tags = meta.get(os.path.normpath(str(path)))
        row = {"file": str(path), "rel": str(path.relative_to(root)) if path != root else path.name,
               "existing": "", "existing_tag": "", "mismatch": False, "note": "", "readable": tags is not None,
               "_tags": tags or {}, "_name_found": None, "_name_from": ""}
        set_new_date(row, None, "")
        if tags is None:
            row.update(action="skipped", note="could not read the photo's metadata - left alone to be safe")
            rows.append(row)
            continue
        found, where, reason = date_from_name(path, root, opts)
        row["_name_found"], row["_name_from"] = found, (f"{where}: {found.source}" if found else "")
        old, old_tag = existing_date(tags)
        row["existing"], row["existing_tag"] = old, old_tag
        if not old:
            if found:
                row["action"] = "will write"
                set_new_date(row, found, row["_name_from"])
            else:
                row.update(action="skipped", note=reason)
        else:
            row["mismatch"] = bool(found) and not matches_name(old, found)
            row["action"] = "already dated"
            if found:
                says = (found.source if found.precision == "decade" else
                        nice_date(_value("exif", found))[:{"year": 4, "month": 7}.get(found.precision, 10)])
                row["note"] = f"name says {says}" if row["mismatch"] else "matches the name"
            else:
                row["note"] = "no date in the name"
            if found and (opts.redo == "all" or (opts.redo == "mismatched" and row["mismatch"])):
                row["action"] = "will redo"
                set_new_date(row, found, row["_name_from"])
        rows.append(row)
    return rows, count(rows)


def count(rows: list[dict]) -> dict:
    c = {k: 0 for k in ("will write", "will redo", "already dated", "skipped", "excluded",
                        "written", "redone", "FAILED", "mismatch")}
    for r in rows:
        c[r["action"]] = c.get(r["action"], 0) + 1
        c["mismatch"] += bool(r["mismatch"] and r["action"] == "already dated")
    return c


def mark_results(rows: list[dict], errors: list[tuple[str, str]]) -> None:
    """After writing, update rows to 'written' / 'redone' / 'FAILED'."""
    failed = dict(errors)
    for r in rows:
        if r["action"] in ("will write", "will redo"):
            if r["file"] in failed:
                r["action"], r["note"] = "FAILED", failed[r["file"]]
            else:
                r["action"] = "written" if r["action"] == "will write" else "redone"


# ---------------------------------------------------------------------------
# Test on copies: try the changes on one photo of each type before the real run
# ---------------------------------------------------------------------------

def file_type(row: dict) -> str:
    return row["_tags"].get("File:FileType") or Path(row["file"]).suffix.lstrip(".").upper() or "?"


def pick_samples(rows: list[dict]) -> list[dict]:
    """One photo of each file type that would get a date, plus one per type whose existing
    date would be replaced (the riskier change), if there are any."""
    picked, seen = [], set()
    for r in rows:
        if r["action"] in ("will write", "will redo"):
            kind = (file_type(r), r["action"])
            if kind not in seen:
                seen.add(kind)
                picked.append(r)
    return sorted(picked, key=lambda r: (file_type(r), r["action"]))


def default_test_folder() -> Path:
    base = Path.home() / "Pictures"
    if not base.is_dir():
        base = Path.home()
    return base / f"Photo Dater test {dt.datetime.now():%Y-%m-%d %H.%M.%S}"


def test_on_copies(rows: list[dict], test_dir: Path, exiftool: list[str],
                   set_file_time: bool = False, progress=None) -> list[dict]:
    """Copy the sample photos into test_dir, write the planned changes into the COPIES only,
    then read the copies back and check every tag. The original photos are never opened for
    writing. Returns one result per sample:
      {"type", "row", "copy", "changes", "error", "checks": [(label, expected, actual, ok)], "ok"}
    """
    samples = pick_samples(rows)
    test_dir.mkdir(parents=True, exist_ok=True)
    results, jobs = [], []
    for i, r in enumerate(samples):
        if progress:
            progress("Copying test photos ...", i, len(samples))
        src = Path(r["file"])
        dest = test_dir / src.name
        n = 2
        while dest.exists():  # two samples with the same name from different folders
            dest = test_dir / f"{src.stem} ({n}){src.suffix}"
            n += 1
        shutil.copy2(src, dest)
        changes = describe_changes(r, set_file_time, backup=False)
        jobs.append((str(dest), changes))
        results.append({"type": file_type(r), "row": r, "copy": dest, "changes": changes})
    if progress:
        progress("Writing dates into the copies ...", 0, 0)
    _, errors = write_dates(jobs, exiftool, backup=False)
    failed = dict(errors)
    after = read_metadata([res["copy"] for res in results], exiftool)
    for res in results:
        res["error"] = failed.get(str(res["copy"]), "")
        tags = after.get(os.path.normpath(str(res["copy"]))) or {}
        res["checks"] = []
        for c in res["changes"]:
            if not c.tag or not c.key:
                continue
            expected = c.old if c.new is None else c.new
            actual = tags.get(c.key, "")
            res["checks"].append((c.label, expected, actual, actual[:len(expected)] == expected))
        res["ok"] = not res["error"] and bool(res["checks"]) and all(ok for *_, ok in res["checks"])
    return results


def describe_test_result(res: dict) -> str:
    """One line for a test result, e.g. '✓ date taken is now 1998-01-01 12:00 (5 of 5 tags as previewed)'."""
    if res["error"]:
        return f"✗ couldn't be written: {res['error']}"
    good = sum(1 for *_, ok in res["checks"] if ok)
    taken = next((actual for label, _e, actual, _ok in res["checks"] if label.startswith("EXIF DateTimeOriginal")), "")
    if res["ok"]:
        what = "re-dated" if res["row"]["action"] == "will redo" else "dated"
        src = res["row"]["from"]   # e.g. "filename: 1880s" or "folder '1980s scans': 1980"
        where = "typed in" if src.startswith("typed") else "from " + src.replace(": ", " '", 1) + "'" \
            if src.startswith("filename") else "from " + src.split(":")[0]
        return (f"✓ {what}: date taken is now {nice_date(taken)} ({where}) "
                f"- {good} of {len(res['checks'])} tags as previewed")
    wrong = [f"{label} is '{actual or 'empty'}', expected '{exp}'" for label, exp, actual, ok in res["checks"] if not ok]
    return "✗ not as previewed: " + "; ".join(wrong)


def write_report(rows: list[dict], path: Path, set_file_time=False, backup=True) -> None:
    fields = ["file", "action", "current_date", "new_date", "precision", "new_date_from", "changes", "note"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            ch = [c for c in describe_changes(r, set_file_time, backup) if c.tag]
            w.writerow({"file": r["file"], "action": r["action"],
                        "current_date": f"{r['existing']} ({r['existing_tag']})" if r["existing"] else "",
                        "new_date": r["date"], "precision": r["precision"], "new_date_from": r["from"],
                        "changes": "; ".join(f"{c.label}: " + (f"kept {c.old}" if c.new is None else
                                                               f"{c.old or 'empty'} -> {c.new}") for c in ch),
                        "note": r["note"]})


def describe_date(row: dict) -> str:
    f: Found = row["_found"]
    shown = f"{f.when:%Y-%m-%d %H:%M:%S}" if f.precision == "second" else f"{f.when:%Y-%m-%d %H:%M}"
    what = {"decade": "decade", "year": "year", "month": "year+month", "day": "date",
            "second": "date+time"}[f.precision]
    src = row["from"]
    if src.startswith("typed"):
        return f"{shown}   (typed in)"
    return f"{shown}   ({what} '{f.source}' from {src.split(':', 1)[0]})"


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def print_preview(rows, c, limit, details, set_file_time, backup) -> None:
    will = [r for r in rows if r["action"] == "will write"]
    redo = [r for r in rows if r["action"] == "will redo"]
    cant = [r for r in rows if r["action"] == "skipped"]
    dated_kept = c["already dated"]
    n = len(rows)
    print(f"\nChecked {n} photo{'s' if n != 1 else ''}: {len(will) + len(cant)} have no date, "
          f"{dated_kept + len(redo)} already have one.")

    def shown(lst):
        return lst if limit <= 0 else lst[:limit]

    def more(lst):
        if limit > 0 and len(lst) > limit:
            print(f"  ... and {len(lst) - limit} more (see the report, or use --show-all)")

    def show_list(lst, title):
        print(f"\n=== {title} ===")
        width = min(60, max(len(r["rel"]) for r in shown(lst)))
        for r in shown(lst):
            before = f"{nice_date(r['existing'])}  ->  " if r["existing"] else ""
            print(f"  {r['rel']:<{width}}  {before}{describe_date(r) if not before else describe_date(r).split('   ')[0]}")
            if details:
                for line in format_changes(describe_changes(r, set_file_time, backup)):
                    print(f"      {line}")
        more(lst)

    if will:
        show_list(will, f"PREVIEW: {len(will)} photo{'s' if len(will) != 1 else ''} will get a date")
    if redo:
        show_list(redo, f"PREVIEW: {len(redo)} photo{'s' if len(redo) != 1 else ''} already have a date "
                        "that will be REPLACED  (current -> new)")
    if (will or redo) and not details:
        print("\n  Use --details to see every tag that changes in each file."
              + ("\n  A backup copy (name_original) is kept of each changed photo." if backup
                 else "\n  No backup copies will be kept."))
    if cant:
        print(f"\n=== {len(cant)} photo{'s' if len(cant) != 1 else ''} can't be dated - not changed ===")
        width = min(60, max(len(r["rel"]) for r in shown(cant)))
        for r in shown(cant):
            print(f"  {r['rel']:<{width}}  {r['note']}")
        more(cant)
    if dated_kept:
        mm = c["mismatch"]
        print(f"\n{dated_kept} photo{'s' if dated_kept != 1 else ''} already {'have' if dated_kept != 1 else 'has'} "
              "a date and will be left alone.")
        if mm:
            print(f"  {mm} of them {'have' if mm != 1 else 'has'} a date that doesn't match the year in the name, e.g.:")
            for r in [r for r in rows if r["mismatch"] and r["action"] == "already dated"][:5]:
                print(f"    {r['rel']}  (has {nice_date(r['existing'])}, {r['note']})")
            print("  To replace those with the date from the name, add --redo-mismatched")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="photo-dater",
        description="Find photos that have no date metadata and add the date from their filenames. "
                    "Shows a preview of every change and asks before writing anything.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
               "  photo-dater /mnt/nas/photos                    preview, then asks whether to apply\n"
               "  photo-dater /mnt/nas/photos --details          preview every tag change per file\n"
               "  photo-dater /mnt/nas/photos --redo-mismatched  also fix photos whose date doesn't match the name\n"
               "  photo-dater /mnt/nas/photos --preview          preview only, never asks or writes\n"
               "  photo-dater --gui /mnt/nas/photos              open the desktop app on that folder\n"
               "  photo-dater                                    open the desktop app",
    )
    ap.add_argument("folder", type=Path, help="folder (searched recursively) or single file")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--preview", "--dry-run", action="store_true",
                      help="only show what would change; never ask, never write")
    mode.add_argument("--apply", action="store_true", help="write without asking for confirmation (for scripts)")
    mode.add_argument("--test", nargs="?", const="", metavar="TEST_FOLDER", type=str,
                      help="try the changes on COPIES of one photo of each type, in TEST_FOLDER "
                           "(default: a new folder in ~/Pictures); your photos are not changed")
    redo = ap.add_mutually_exclusive_group()
    redo.add_argument("--redo-mismatched", action="store_true",
                      help="also re-date photos whose existing date doesn't match the date in their name")
    redo.add_argument("--redo-all", "--force", action="store_true",
                      help="also re-date ALL photos that already have a date, from their names")
    ap.add_argument("--details", action="store_true",
                    help="in the preview, show every tag's current value and new value for each file")
    ap.add_argument("--show-all", action="store_true", help="list every file in the preview (default: first 100 per group)")
    ap.add_argument("--use-folder-names", action="store_true",
                    help="if the filename has no date, look at parent folder names (e.g. 'Photos/1998/beach.jpg')")
    ap.add_argument("--default-month", type=int, default=1, metavar="M",
                    help="month to use when only the year is known (default 1)")
    ap.add_argument("--default-day", type=int, default=1, metavar="D",
                    help="day to use when only the year/month is known (default 1)")
    ap.add_argument("--default-time", default="12:00:00", metavar="HH:MM:SS",
                    help="time to use when none is in the filename (default 12:00:00, avoids time-zone date shifts)")
    ap.add_argument("--no-backup", action="store_true",
                    help="don't keep ExifTool's 'name.jpg_original' backup copies")
    ap.add_argument("--set-file-time", action="store_true",
                    help="also set the file's modified time to the photo date")
    ap.add_argument("--include-videos", action="store_true", help="also process mp4/mov files")
    ap.add_argument("--report", type=Path, default=Path("photo_dater_report.csv"),
                    help="CSV report path (default photo_dater_report.csv)")
    ap.add_argument("--exiftool", default="exiftool", help="path to exiftool if not on PATH")
    args = ap.parse_args(argv)

    exiftool = find_exiftool(args.exiftool)
    if not exiftool:
        print(f"ExifTool not found. {install_exiftool_hint()} "
              "(or pass --exiftool /path/to/exiftool).", file=sys.stderr)
        return 2
    if not args.folder.exists():
        print(f"Not found: {args.folder}", file=sys.stderr)
        return 2
    try:
        H, M, S = (int(x) for x in args.default_time.split(":"))
        opts = Options(args.use_folder_names, args.default_month, args.default_day, dt.time(H, M, S),
                       args.include_videos,
                       "all" if args.redo_all else "mismatched" if args.redo_mismatched else "none")
        dt.date(2000, args.default_month, args.default_day)
    except ValueError:
        print("Invalid --default-month/--default-day/--default-time", file=sys.stderr)
        return 2
    backup = not args.no_backup
    tty = sys.stdout.isatty()

    def show(stage, done, total):
        if tty:
            print(f"\r  {stage} {done}/{total}" if total else f"\r  {stage}", end="", flush=True)

    print(f"Scanning {args.folder} ...")
    rows, c = plan(args.folder, opts, exiftool, progress=show)
    if tty:
        print("\r" + " " * 70 + "\r", end="")
    print_preview(rows, c, 0 if args.show_all else 100, args.details, args.set_file_time, backup)
    write_report(rows, args.report, args.set_file_time, backup)
    print(f"\nFull list: {args.report.resolve()}")

    jobs = jobs_from_rows(rows, args.set_file_time)
    if not jobs:
        print("\nNothing to change.")
        return 0
    if args.preview:
        print("\nPreview only - nothing was changed.")
        return 0
    if args.test is not None:
        test_dir = Path(args.test).expanduser() if args.test else default_test_folder()
        results = test_on_copies(rows, test_dir, exiftool, args.set_file_time)
        print("\n=== TEST ON COPIES - your original photos have not been changed ===")
        redo_part = (", plus one per type whose existing date will be replaced"
                     if any(r["row"]["action"] == "will redo" for r in results) else "")
        print(f"Copied {len(results)} photo{'s' if len(results) != 1 else ''} (one of each type{redo_part}) to:\n"
              f"  {test_dir}\n")
        width = max(len(r["copy"].name) for r in results)
        for res in results:
            print(f"  {res['type']:<5} {res['copy'].name:<{width}}  {describe_test_result(res)}")
        if all(r["ok"] for r in results):
            print("\nAll test copies came out exactly as previewed. Open the test folder in your photo app to\n"
                  "check them; when you're happy, run the same command without --test to do the real thing.")
            return 0
        print("\nSome test copies did NOT come out as previewed - check the messages above before running\n"
              "on your real photos.")
        return 1
    n_new, n_redo = c["will write"], c["will redo"]
    if not args.apply:
        if not sys.stdin.isatty():
            print("\nPreview only - nothing was changed (run with --apply to write without asking).")
            return 0
        what = " and ".join(x for x in (
            f"add a date to {n_new} photo{'s' if n_new != 1 else ''}" if n_new else "",
            f"REPLACE the date in {n_redo} photo{'s' if n_redo != 1 else ''}" if n_redo else "") if x)
        if n_redo and not backup:
            print("\nWARNING: backups are off, so the dates being replaced can't be restored afterwards.")
        try:
            answer = input(f"\n{what[0].upper() + what[1:]}? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing was changed.")
            return 0

    print(f"\nWriting {len(jobs)} photos ...")
    ok, errors = write_dates(jobs, exiftool, backup=backup,
                             progress=lambda d, t: tty and print(f"\r  written {d}/{t}", end="", flush=True))
    if tty:
        print()
    mark_results(rows, errors)
    write_report(rows, args.report, args.set_file_time, backup)
    print(f"Done: {ok} written, {len(errors)} failed.")
    for path, msg in errors[:20]:
        print(f"  ! {path}: {msg}")
    if backup and ok:
        print(f"To undo: exiftool -restore_original -r \"{args.folder}\"")
    print(f"Report updated: {args.report.resolve()}")
    return 1 if errors else 0


def entry_point() -> int:
    """'photo-dater' command: no arguments (or --gui) opens the app, otherwise the command line."""
    args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]  # macOS Finder adds -psn_... on old systems
    if args and args[0] == "--version":
        et = find_exiftool()
        ver = subprocess.run([*et, "-ver"], capture_output=True, text=True).stdout.strip() if et else ""
        print(f"photo-dater {version_string()}  (ExifTool {ver or 'not found'}" + (f": {' '.join(et)})" if et else ")"))
        return 0
    if not args or args[0] == "--gui":
        try:
            import photo_dater_gui
        except ImportError as e:  # tkinter missing
            print(f"Can't open the app window ({e}).\n"
                  + ("Install Tkinter ('brew install python-tk') or use the command line:\n" if IS_MAC else
                     "Install Tkinter ('sudo apt install python3-tk') or use the command line:\n") +
                  "  photo-dater --help", file=sys.stderr)
            return 2
        return photo_dater_gui.run(args[1] if len(args) > 1 else None)
    return main(args)


if __name__ == "__main__":
    sys.exit(entry_point())
