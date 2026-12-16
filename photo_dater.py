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

Requires: Python 3.8+ and ExifTool (https://exiftool.org). The macOS and Windows
apps have ExifTool built in.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

# Raise for every fix (1.4.2) or new feature (1.5.0) - see CLAUDE.md. Keep this line exactly
# in this form: build-deb.sh, mac/ and windows/ read the number from it.
__version__ = "1.11.2"
try:  # the build scripts record which git commit a package was built from
    from _build_info import BUILD as __build__
except ImportError:
    __build__ = ""


def version_string() -> str:
    return __version__ + (f" (build {__build__})" if __build__ else "")
IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"
# On Windows, keep ExifTool (a console program) from flashing up a black window for every call
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WINDOWS else {}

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
# Year + month: 2004-07, 2004_07, 2004 07 (a separator is required, else "200407" is ambiguous)
RE_YEAR_MONTH = re.compile(r"(?<!\d)(?P<y>(?:18|19|20)\d\d)[-_. ](?P<m>[01]\d)(?!\d)")   # 1969-09, 1969 09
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


def _norm(path) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.path.expanduser(str(path)))))


def is_folder_path(entry: str) -> bool:
    """An exclusion is a folder path if it has a slash in it (or ~); otherwise it's a folder name/pattern."""
    return "/" in entry or "\\" in entry or entry.startswith("~") or os.path.isabs(entry)


def _fold_name(name: str) -> str:
    """A folder name for comparing: any case, any run of spaces, and accents however they're stored."""
    return unicodedata.normalize("NFC", " ".join(name.split())).casefold()


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def same_folder_in(root: Path, path) -> Path | None:
    """The folder inside root that path means, or None.

    Usually that's path itself. But a network share can be reached by more than one path (on KDE it is
    mounted under /run/user/1000/kio-fuse-XXXXXX/..., and the random part changes each session), so a
    folder picked one way may not be inside the photos folder as it was opened another way. Then, if
    path goes through a folder with the photos folder's name, the rest of it is looked for inside root:
    .../kio-fuse-abc/smb/nas/photo/Holidays is root/Holidays when root is .../kio-fuse-xyz/smb/nas/photo.
    """
    p = Path(path).expanduser()
    if _inside(_norm(p), _norm(root)):
        return p
    parts = p.parts
    for i, part in enumerate(parts[:-1]):
        if _fold_name(part) == _fold_name(root.name):
            candidate = root.joinpath(*parts[i + 1:])
            if candidate.is_dir():
                return candidate
    return None


def exclusion_rules(root: Path, exclude) -> tuple[list[str], set[str]]:
    """Split the folders to leave out into (name patterns, normalised folder paths).

    - A name or pattern ("Screenshots", "*edits*") skips every folder with that name, at any depth.
      Case and extra spaces don't matter.
    - A path ("Holidays/2019 prints", "/mnt/nas/photos/Scans") skips that one folder. A relative path is
      taken from the photos folder (and, for paths typed in a terminal, from the current folder too). An
      absolute path that reaches the photos folder by another route also counts (see same_folder_in).
    Either way, everything inside a skipped folder is skipped too.
    """
    names, paths = [], set()
    for e in exclude or ():
        e = str(e).strip()
        if not e:
            continue
        if is_folder_path(e):
            p = Path(e).expanduser()
            paths.add(_norm(p if p.is_absolute() else root / p))
            if not p.is_absolute():
                paths.add(_norm(p))
            elif root.is_dir():
                same = same_folder_in(root, p)
                if same is not None:
                    paths.add(_norm(same))
        else:
            names.append(_fold_name(e))
    return names, paths


def describe_exclusion(entry: str, root: Path | None = None) -> str:
    """How an exclusion is shown: a folder inside the photos folder relative to it, e.g. 'Holidays/2019'."""
    if root and is_folder_path(entry) and Path(entry).is_absolute():
        try:
            rel = Path(entry).relative_to(root)
            return str(rel) if str(rel) != "." else entry
        except ValueError:
            pass
    return entry


def _is_left_out(folder: Path, names: list[str], paths: set[str]) -> bool:
    return any(fnmatch.fnmatchcase(_fold_name(folder.name), n) for n in names) or bool(paths and _norm(folder) in paths)


def leave_out(rows: list[dict], root: Path, exclude) -> tuple[list[dict], list[Path]]:
    """Take the photos in left-out folders off a preview that was made before they were left out, without
    scanning again. Returns (the rows to keep, the folders whose photos were taken off)."""
    names, paths = exclusion_rules(root, exclude)
    kept, folders = [], set()
    for r in rows:
        try:
            rel = Path(r["file"]).parent.relative_to(root)
        except ValueError:
            kept.append(r)
            continue
        folder, hit = root, None
        for part in rel.parts:
            folder = folder / part
            if _is_left_out(folder, names, paths):
                hit = folder
                break
        if hit is None:
            kept.append(r)
        else:
            folders.add(hit)
    return kept, sorted(folders)


def iter_files(root: Path, include_videos: bool, exclude=(), skipped: list | None = None):
    """Every photo under root (or root itself if it's a file), leaving out hidden/NAS system folders and
    the folders in exclude (see exclusion_rules). The folders left out because of exclude are added to
    skipped, if given."""
    exts = PHOTO_EXTS | (VIDEO_EXTS if include_videos else set())
    if root.is_file():
        yield root
        return
    names, paths = exclusion_rules(root, exclude)

    def excluded(dirpath: str, d: str) -> bool:
        if _is_left_out(Path(dirpath) / d, names, paths):
            if skipped is not None:
                skipped.append(Path(dirpath) / d)
            return True
        return False

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(SKIP_DIR_PREFIXES) and not excluded(dirpath, d))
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
    "XMP-exif:DateTimeOriginal": "XMP:DateTimeOriginal",
    "XMP-photoshop:DateCreated": "XMP:DateCreated",
    "IPTC:DateCreated": "IPTC:DateCreated",
    "PNG:CreationTime": "PNG:CreationTime",
    "QuickTime:CreateDate": "QuickTime:CreateDate",   # for videos this is the recording date
}
# Read too, but NOT a "date taken": EXIF CreateDate / XMP CreateDate are when the file was created or
# digitised (e.g. the day a print was scanned, stamped by Photoshop Elements or a scanner). Photos that
# only have these still get a date taken from their name, and these values are kept as they are.
EXTRA_READ = {"EXIF:CreateDate": "EXIF:CreateDate", "XMP-xmp:CreateDate": "XMP:CreateDate",
              "EXIF:ModifyDate": "EXIF:ModifyDate", "IPTC:TimeCreated": "IPTC:TimeCreated",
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


def run_exiftool(exiftool: list[str], args: list[str]) -> subprocess.CompletedProcess:
    """Run ExifTool with these arguments and capture what it prints.

    On Windows the arguments go in a UTF-8 argument file (-@) rather than on the command line, which is
    limited to 32,767 characters (a batch of photos can need more) and can lose characters a filename may
    have. With -charset filename=utf8, ExifTool reads the names in that file as UTF-8.
    """
    if not IS_WINDOWS:
        return subprocess.run([*exiftool, *args], capture_output=True, text=True, encoding="utf-8")
    fd, argfile = tempfile.mkstemp(prefix="photo-dater-args-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(args) + "\n")
        return subprocess.run([*exiftool, "-charset", "filename=utf8", "-@", argfile], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", **NO_WINDOW)
    finally:
        os.remove(argfile)


def read_metadata(files: list[Path], exiftool: str) -> dict[str, dict | None]:
    """Read the date tags of each file (one ExifTool call per 500 files).

    Returns {normalised path: {group0-key: value}}, or None for files whose
    metadata can't be read (those are always skipped, to be safe).
    """
    result: dict[str, dict | None] = {}
    wanted = list(EXISTING_DATE_TAGS) + list(EXTRA_READ)
    for chunk in _chunks(files, 500):
        args = ["-json", "-G0", "-q", "-q", "-charset", "filename=utf8", "-File:FileType"]
        args += [f"-{t}" for t in wanted] + ["--"] + [str(f) for f in chunk]
        out = run_exiftool(exiftool, args)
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
    if found.precision in ("day", "second") and len(have) == 3:
        # Allow a day either way: phone/camera names are sometimes in a different time zone (UTC)
        # from the photo's own date, so "IMG_20150612_235959" can carry 2015-06-13 00:30 legitimately.
        try:
            return abs((dt.date(*have) - w.date()).days) <= 1
        except ValueError:
            return False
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


FRIENDLY_ERRORS = [  # (text in ExifTool's message, what it means)
    ("Error creating file", "couldn't save it - the folder is read-only or you don't have permission to change it"),
    ("Error renaming", "couldn't save it - the folder is read-only or you don't have permission to change it"),
    ("Permission denied", "no permission to change this file"),
    ("No such file", "the file wasn't there any more (moved, deleted, or the NAS disconnected?)"),
    ("not found", "the file wasn't there any more (moved, deleted, or the NAS disconnected?)"),
    ("Not a valid", "the file is damaged, or isn't really the type its name says"),
    ("Corrupted", "the file's metadata is damaged"),
    ("No space", "the disk is full"),
    ("Can't currently write", "this kind of file can't have dates written to it"),
]


def friendly_error(message: str) -> str:
    """Plain-English version of an ExifTool error, keeping the original for anyone who needs it."""
    for needle, meaning in FRIENDLY_ERRORS:
        if needle.lower() in message.lower():
            return f"{meaning} ({message.splitlines()[0][:200]})"
    return message


def jobs_from_rows(rows: list[dict], set_file_time: bool) -> list[tuple[str, list[Change]]]:
    return [(r["file"], describe_changes(r, set_file_time, backup=False))
            for r in rows if r["action"] in ("will write", "will redo")]


TMP_SUFFIX = ".photo-dater-tmp"   # a finished copy waiting to replace its original (local-copies mode)


def write_dates(jobs: list[tuple[str, list[Change]]], exiftool: str, backup: bool,
                progress=None, local_copies: bool = False) -> tuple[int, list[tuple[str, str]]]:
    """Apply the changes. Files needing identical changes share one ExifTool call.

    local_copies: copy each batch to a work folder on this computer (the temp folder), write the dates there,
    then put the results back. Much faster for photos on a NAS, where ExifTool's many small reads and
    writes are slow over the network. Each original is replaced in one step (never half-written).

    Returns (number written, [(path, error message), ...]).
    """
    groups: dict[tuple, list[str]] = {}
    for path, changes in jobs:
        groups.setdefault(tuple(_write_args(changes)), []).append(path)

    ok, errors, done, total = 0, [], 0, len(jobs)
    if local_copies:
        _remove_stale_work_folders()
    for args, paths in groups.items():
        for chunk in (_size_chunks(paths) if local_copies else _chunks(paths, 200)):
            if local_copies:
                n, errs = _write_via_local_copies(chunk, args, exiftool, backup)
            else:
                n, errs = _run_exiftool(chunk, args, exiftool, backup)
            ok += n
            errors += errs
            done += len(chunk)
            if progress:
                progress(done, total)
    return ok, errors


def _run_exiftool(paths: list[str], args, exiftool: list[str], backup: bool) -> tuple[int, list[tuple[str, str]]]:
    """Run one ExifTool write over paths; if it fails, retry one by one so one bad file doesn't sink the rest."""
    cmd = ["-q", "-m", "-charset", "filename=utf8", "-P", *args]
    if not backup:
        cmd.append("-overwrite_original")
    cmd.append("--")
    res = run_exiftool(exiftool, cmd + list(paths))
    if res.returncode == 0:
        return len(paths), []
    ok, errors = 0, []
    for p in paths:
        r = run_exiftool(exiftool, cmd + [p])
        if r.returncode == 0:
            ok += 1
        else:
            errors.append((p, friendly_error((r.stderr or r.stdout).strip() or "unknown error")))
    return ok, errors


def _size_chunks(paths: list[str], max_files: int = 50, max_bytes: int = 2 * 1024 ** 3):
    """Batches small enough that the local work folder never holds more than ~2 GB at once."""
    batch, size = [], 0
    for p in paths:
        try:
            n = os.path.getsize(p)
        except OSError:
            n = 0
        if batch and (len(batch) >= max_files or size + n > max_bytes):
            yield batch
            batch, size = [], 0
        batch.append(p)
        size += n
    if batch:
        yield batch


def _remove_stale_work_folders(older_than_hours: float = 1.0) -> None:
    """Tidy up work folders left in the temp folder by a run that was killed (e.g. a power cut)."""
    import time
    for d in Path(tempfile.gettempdir()).glob("photo-dater-work-*"):
        try:
            if time.time() - d.stat().st_mtime > older_than_hours * 3600:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _write_via_local_copies(paths: list[str], args, exiftool: list[str],
                            backup: bool) -> tuple[int, list[tuple[str, str]]]:
    work = Path(tempfile.mkdtemp(prefix="photo-dater-work-"))
    try:
        local_of, errors = {}, []
        for i, p in enumerate(paths):
            local = work / f"{i:05d}{Path(p).suffix}"
            try:
                shutil.copy2(p, local)   # keeps the file's modified time
                local_of[p] = str(local)
            except OSError as e:
                errors.append((p, friendly_error(f"couldn't copy it to this computer: {e}")))
        _, errs = _run_exiftool(list(local_of.values()), args, exiftool, backup=False)
        failed_local = dict(errs)
        original_of = {v: k for k, v in local_of.items()}
        errors += [(original_of[lp], msg) for lp, msg in failed_local.items()]
        ok = 0
        for p, local in local_of.items():
            if local in failed_local:
                continue
            try:
                _put_back(local, p, backup)
                ok += 1
            except OSError as e:
                errors.append((p, friendly_error(f"couldn't save it back: {e}")))
        return ok, errors
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _put_back(local: str, original: str, backup: bool) -> None:
    """Replace original with the finished local copy, safely:
    1. upload it next to the original under a temporary name,
    2. if backups are on, keep the original as name_original (like ExifTool; an existing backup is kept),
    3. swap the new file into place in one step, so the photo is never missing or half-written."""
    tmp = original + TMP_SUFFIX
    shutil.copy2(local, tmp)
    try:
        if backup:
            keep = original + "_original"
            if not os.path.exists(keep):
                try:
                    os.link(original, keep)          # instant where the NAS supports it
                except OSError:
                    shutil.copy2(original, keep)
        os.replace(tmp, original)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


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
    redo: str = "mismatched"   # which already-dated photos to re-date: "none", "mismatched" (default) or "all"
    exclude: tuple = ()        # folders to leave out: names/patterns or paths (see exclusion_rules)


def find_exiftool(name: str = "exiftool") -> list[str] | None:
    """The command that runs ExifTool, as a list (e.g. ["exiftool"] or ["/usr/bin/perl", ".../exiftool"]).

    Looks, in order, for: an explicit path or $PHOTO_DATER_EXIFTOOL, the copy bundled inside the
    macOS or Windows app, ExifTool on the PATH, then the usual Homebrew/MacPorts locations (an app started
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
    bundled = runnable(bundle / "exiftool" / ("exiftool.exe" if IS_WINDOWS else "exiftool"))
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
    if IS_WINDOWS:
        return "Install it with 'winget install OliverBetz.ExifTool', or from https://exiftool.org"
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


def plan(folder: Path, opts: Options, exiftool: str, progress=None, skipped_folders: list | None = None):
    """Work out what to do with every photo under folder. Changes nothing.

    The folders left out because of opts.exclude are added to skipped_folders, if given.

    Returns (rows, counts). Each row's "action" is one of:
      will write    - no date yet; will get the date from its name
      skipped       - no date yet, and none can be worked out (or unreadable)
      already dated - has a date; left alone
      will redo     - has a date that will be REPLACED (only with opts.redo)
    """
    if progress:
        progress("Finding photos ...", 0, 0)
    files = list(iter_files(folder, opts.include_videos, opts.exclude, skipped_folders))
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
                        "written", "redone", "FAILED", "mismatch", "verified")}
    for r in rows:
        c[r["action"]] = c.get(r["action"], 0) + 1
        c["verified"] += bool(r.get("verified"))
        c["mismatch"] += bool(r["mismatch"] and r["action"] == "already dated")
    return c


def verify_written(rows: list[dict], exiftool: list[str]) -> int:
    """Read back every photo that was just written and check its date taken is the one planned
    (and, when it came from the name, that it agrees with the filename). Photos that don't check
    out are marked FAILED with the reason. Returns how many were checked and confirmed."""
    done = [r for r in rows if r["action"] in ("written", "redone")]
    if not done:
        return 0
    meta: dict[str, dict | None] = {}
    for chunk in _chunks([Path(r["file"]) for r in done], 500):
        meta.update(read_metadata(chunk, exiftool))
    confirmed = 0
    for r in done:
        tags = meta.get(os.path.normpath(r["file"])) or {}
        expected = _value("exif", r["_found"])
        actual = tags.get("EXIF:DateTimeOriginal", "")
        name = r.get("_name_found")
        if actual[:19] != expected:
            r["action"], r["verified"] = "FAILED", False
            r["note"] = (f"written, but checking it afterwards found the date taken is "
                         f"'{actual or 'empty'}' instead of '{expected}'")
        elif name and not r["from"].startswith("typed") and not matches_name(actual, name):
            r["action"], r["verified"] = "FAILED", False
            r["note"] = f"date taken is {nice_date(actual)}, which doesn't match the filename ({name.source})"
        else:
            r["verified"] = True
            confirmed += 1
    return confirmed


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


# ---------------------------------------------------------------------------
# Report after a run: a readable page (HTML) and a spreadsheet (CSV)
# ---------------------------------------------------------------------------

REDO_LABELS = {"none": "no", "mismatched": "only those that didn't match their name", "all": "all of them",
               "chosen": "only the ones you chose"}


def reports_folder() -> Path:
    base = Path.home() / "Documents"
    return (base if base.is_dir() else Path.home()) / "Photo Dater reports"


def _fmt_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{m} min {s} s"
    h, m = divmod(m, 60)
    return f"{h} h {m} min"


def save_run_report(rows: list[dict], folder: Path, started: dt.datetime, finished: dt.datetime,
                    backup: bool, set_file_time: bool, settings: dict | None = None,
                    out_dir: Path | None = None) -> tuple[Path, Path]:
    """Save the report of a finished run. Returns (html path, csv path)."""
    out_dir = out_dir or reports_folder()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"Photo Dater report {finished:%Y-%m-%d %H.%M.%S} - {folder.name or 'photos'}"
    stem = re.sub(r'[\\/:*?"<>|]', "_", stem)
    html_path, csv_path = out_dir / f"{stem}.html", out_dir / f"{stem}.csv"
    write_report(rows, csv_path, set_file_time, backup)
    html_path.write_text(html_report(rows, folder, started, finished, backup, set_file_time, settings or {},
                                     csv_path.name), encoding="utf-8")
    return html_path, csv_path


def html_report(rows: list[dict], folder: Path, started: dt.datetime, finished: dt.datetime,
                backup: bool, set_file_time: bool, settings: dict, csv_name: str = "") -> str:
    import html as h
    c = count(rows)
    groups = [  # (id, title, actions, open by default, columns)
        ("failed", "Failed", {"FAILED"}, True, "Problem"),
        ("redone", "Re-dated (existing date replaced)", {"redone"}, True, "Date from"),
        ("written", "Dated", {"written"}, True, "Date from"),
        ("skipped", "Couldn't be dated (not changed)", {"skipped"}, True, "Reason"),
        ("excluded", "You chose not to change", {"excluded"}, False, ""),
        ("kept", "Already had a date (left alone)", {"already dated", "will write", "will redo"}, False, "Note"),
    ]
    tiles = [("Dated", c["written"], "good"), ("Re-dated", c["redone"], "good"),
             ("Failed", c["FAILED"], "bad" if c["FAILED"] else ""),
             ("Couldn't be dated", c["skipped"], "warn" if c["skipped"] else ""),
             ("Left alone", c["already dated"] + c["excluded"], "")]

    def esc(x):
        return h.escape(str(x))

    def table(lst, extra):
        out = ["<table><thead><tr><th>Photo</th><th>Date before</th><th>Date now</th>"
               + (f"<th>{esc(extra)}</th>" if extra else "") + "</tr></thead><tbody>"]
        for r in lst:
            before = nice_date(r["existing"]) if r["existing"] else "—"
            now = (r["date"][:16] if r["action"] in ("written", "redone") else before)
            if extra == "Date from":
                note = r["from"]
            elif extra:
                note = r["note"]
            else:
                note = ""
            out.append(f"<tr><td class=p>{esc(r['rel'])}</td><td>{esc(before)}</td><td>{esc(now)}</td>"
                       + (f"<td>{esc(note)}</td>" if extra else "") + "</tr>")
        out.append("</tbody></table>")
        return "".join(out)

    sections = []
    for gid, title, actions, is_open, extra in groups:
        lst = [r for r in rows if r["action"] in actions]
        if not lst:
            continue
        big = len(lst) > 500
        sections.append(f"<details id={gid}{'' if (big or not is_open) else ' open'}><summary><h2>{esc(title)}"
                        f" <span class=n>{len(lst)}</span></h2></summary>{table(lst, extra)}</details>")

    undo = (f"<p>Backups of the originals were kept next to each photo (<code>photo.jpg_original</code>). "
            f"To undo everything, use <b>Backups ▾ → Undo all changes in this folder</b> in Photo Dater, or run "
            f"<code>exiftool -restore_original -r \"{esc(folder)}\"</code>. When you're happy, "
            f"<b>Backups ▾ → Delete backups</b> frees the space.</p>") if backup else \
        "<p>Backups were turned off for this run, so the changes can't be undone automatically.</p>"
    opts = [("Folder", str(folder)), ("Started", f"{started:%Y-%m-%d %H:%M:%S}"),
            ("Finished", f"{finished:%Y-%m-%d %H:%M:%S}"),
            ("Time taken", _fmt_duration((finished - started).total_seconds())),
            ("Photos checked", str(len(rows))),
            ("Checked after writing", f"{c['verified']} of {c['written'] + c['redone'] + c['FAILED']} changed photos "
                                      "read back and confirmed"),
            ("Backups", "kept" if backup else "off"),
            ("File modified date set", "yes" if set_file_time else "no"),
            *[(k, str(v)) for k, v in settings.items()],
            ("Photo Dater", version_string())]
    if csv_name:
        opts.append(("Spreadsheet version", csv_name))
    headline = ("Finished with problems - see “Failed” below" if c["FAILED"] else "Finished")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Photo Dater report</title>
<style>
:root {{ --bg:#fbfaf8; --fg:#1d1c1a; --muted:#6b6862; --card:#ffffff; --line:#e4e1db;
        --good:#1f7a45; --bad:#b42318; --warn:#a14f00; --accent:#1a5fb4; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#1b1a19; --fg:#ecebe8; --muted:#a7a39c; --card:#242321;
        --line:#3a3835; --good:#5cc98a; --bad:#ff8a80; --warn:#f0a35b; --accent:#8ab4f8; }} }}
* {{ box-sizing: border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }}
main {{ max-width:1100px; margin:0 auto; padding:28px 16px 60px; }}
h1 {{ font-size:26px; margin:0 0 4px; }} .sub {{ color:var(--muted); margin:0 0 22px; overflow-wrap:anywhere; }}
.tiles {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:12px; margin-bottom:22px; }}
.tile {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px 16px; }}
.tile .v {{ font-size:30px; font-weight:700; font-variant-numeric:tabular-nums; }}
.tile .l {{ color:var(--muted); }} .good .v {{ color:var(--good); }} .bad .v {{ color:var(--bad); }} .warn .v {{ color:var(--warn); }}
.box {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:4px 18px; margin-bottom:22px; }}
details {{ background:var(--card); border:1px solid var(--line); border-radius:12px; margin-bottom:14px; overflow:hidden; }}
summary {{ cursor:pointer; padding:12px 18px; list-style:none; }} summary::-webkit-details-marker {{ display:none; }}
summary h2 {{ display:inline; font-size:17px; margin:0; }} summary::before {{ content:"▸ "; color:var(--muted); }}
details[open] summary::before {{ content:"▾ "; }}
#failed summary h2 {{ color:var(--bad); }}
.n {{ color:var(--muted); font-weight:500; }}
.wrap {{ overflow-x:auto; }}
table {{ width:100%; border-collapse:collapse; font-size:14px; }}
th, td {{ text-align:left; padding:7px 18px; border-top:1px solid var(--line); vertical-align:top; }}
th {{ color:var(--muted); font-weight:600; }} td {{ font-variant-numeric:tabular-nums; }}
td.p {{ overflow-wrap:anywhere; min-width:200px; }}
dl {{ display:grid; grid-template-columns:max-content 1fr; gap:4px 16px; margin:14px 0; }}
dt {{ color:var(--muted); }} dd {{ margin:0; overflow-wrap:anywhere; }}
code {{ font-size:13px; background:var(--bg); padding:1px 5px; border-radius:4px; overflow-wrap:anywhere; }}
</style></head><body><main>
<h1>Photo Dater report</h1>
<p class=sub>{esc(headline)} · {esc(folder)} · {finished:%d %B %Y, %H:%M}</p>
<div class=tiles>{"".join(f'<div class="tile {cls}"><div class=v>{n}</div><div class=l>{esc(lbl)}</div></div>'
                          for lbl, n, cls in tiles)}</div>
<div class=box>{undo}<dl>{"".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in opts)}</dl></div>
{"".join(sections).replace("<table>", "<div class=wrap><table>").replace("</table>", "</table></div>")}
</main></body></html>
"""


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
        show_list(redo, f"PREVIEW: {len(redo)} photo{'s' if len(redo) != 1 else ''} already "
                        f"{'have' if len(redo) != 1 else 'has'} a date that will be REPLACED  (current -> new)")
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
            print("  They're being kept because of --keep-mismatched; leave that out to correct them.")
    if redo and any(r["mismatch"] for r in redo):
        print("\nPhotos whose date doesn't match their filename are corrected from the name. To leave them as\n"
              "they are, add --keep-mismatched.")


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
               "  photo-dater /mnt/nas/photos --exclude Screenshots --exclude \"Holidays/2019 edits\"\n"
               "                                                 leave those folders out\n"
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
    redo.add_argument("--keep-mismatched", action="store_true",
                      help="leave photos alone even when their existing date doesn't match the date in their name "
                           "(by default those are corrected from the name)")
    redo.add_argument("--redo-mismatched", action="store_true",
                      help="correct photos whose existing date doesn't match their name (the default)")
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
    ap.add_argument("--local-copies", action="store_true",
                    help="copy photos to this computer (in the temp folder) to write the dates, then save them back; "
                         "faster for photos on a NAS")
    ap.add_argument("--set-file-time", action="store_true",
                    help="also set the file's modified time to the photo date")
    ap.add_argument("--include-videos", action="store_true", help="also process mp4/mov files")
    ap.add_argument("--exclude", action="append", default=[], metavar="FOLDER",
                    help="leave out this folder and everything in it; repeat for more. A path (with a /) means "
                         "that folder, relative to the photos folder; a plain name or pattern (e.g. 'Screenshots' "
                         "or '*edits*') means every folder with that name")
    ap.add_argument("--report", type=Path, default=Path("photo_dater_report.csv"),
                    help="CSV report path (default photo_dater_report.csv)")
    ap.add_argument("--report-dir", metavar="FOLDER",
                    help="where to save the report after writing (default: ~/Documents/Photo Dater reports)")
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
                       "all" if args.redo_all else "none" if args.keep_mismatched else "mismatched",
                       tuple(args.exclude))
        dt.date(2000, args.default_month, args.default_day)
    except ValueError:
        print("Invalid --default-month/--default-day/--default-time", file=sys.stderr)
        return 2
    backup = not args.no_backup
    tty = sys.stdout.isatty()

    def show(stage, done, total):
        if tty:
            print(f"\r  {stage} {done}/{total}" if total else f"\r  {stage}", end="", flush=True)

    root = args.folder if args.folder.is_dir() else args.folder.parent
    for e in args.exclude:
        if is_folder_path(e) and not any(Path(p).is_dir() for p in exclusion_rules(root, [e])[1]):
            print(f"Note: --exclude {e}: there's no such folder in {root}, so it changes nothing.", file=sys.stderr)

    print(f"Scanning {args.folder} ...")
    skipped_folders: list[Path] = []
    rows, c = plan(args.folder, opts, exiftool, progress=show, skipped_folders=skipped_folders)
    if tty:
        print("\r" + " " * 70 + "\r", end="")
    if skipped_folders:
        n = len(skipped_folders)
        print(f"Left out {n} folder{'s' if n != 1 else ''} (--exclude):")
        for d in skipped_folders[:20]:
            print(f"  {d.relative_to(root)}")
        if n > 20:
            print(f"  ... and {n - 20} more")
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
    started = dt.datetime.now()
    if args.local_copies:
        print(f"  (working on local copies in {tempfile.gettempdir()}, then saving them back)")
    ok, errors = write_dates(jobs, exiftool, backup=backup, local_copies=args.local_copies,
                             progress=lambda d, t: tty and print(f"\r  written {d}/{t}", end="", flush=True))
    if tty:
        print()
    mark_results(rows, errors)
    confirmed = verify_written(rows, exiftool)
    bad_after = [r for r in rows if r["action"] == "FAILED" and r["file"] not in dict(errors)]
    errors += [(r["file"], r["note"]) for r in bad_after]
    write_report(rows, args.report, args.set_file_time, backup)
    print(f"Done: {ok - len(bad_after)} written and checked, {len(errors)} failed.")
    print(f"Checked afterwards: {confirmed} photo{'s' if confirmed != 1 else ''} read back - "
          + ("all have the date taken their filename says." if not bad_after else
             f"{len(bad_after)} did NOT come out as expected (listed below)."))
    for path, msg in errors[:20]:
        print(f"  ! {path}: {msg}")
    if backup and ok:
        print(f"To undo: exiftool -restore_original -r \"{args.folder}\"")
    settings = {"Use folder names": "yes" if args.use_folder_names else "no",
                "Year-only date": f"{args.default_day} {dt.date(2000, args.default_month, 1):%B}",
                "Redo existing dates": REDO_LABELS[opts.redo],
                "Folders left out": ", ".join(args.exclude) or "none",
                "Worked on local copies": "yes" if args.local_copies else "no"}
    html_path, csv_path = save_run_report(rows, args.folder.resolve(), started, dt.datetime.now(), backup,
                                          args.set_file_time, settings,
                                          Path(args.report_dir).expanduser() if args.report_dir else None)
    print(f"\nReport saved:\n  {html_path}\n  {csv_path}  (spreadsheet)")
    return 1 if errors else 0


def entry_point() -> int:
    """'photo-dater' command: no arguments (or --gui) opens the app, otherwise the command line."""
    args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]  # macOS Finder adds -psn_... on old systems
    if IS_WINDOWS:  # print ✓ and photo names whatever the console's code page (no console at all in the app)
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
    if args and args[0] == "--version":
        et = find_exiftool()
        ver = subprocess.run([*et, "-ver"], capture_output=True, text=True, **NO_WINDOW).stdout.strip() if et else ""
        print(f"photo-dater {version_string()}  (ExifTool {ver or 'not found'}" + (f": {' '.join(et)})" if et else ")"))
        return 0
    if not args or args[0] == "--gui":
        try:
            import photo_dater_gui
        except ImportError as e:  # tkinter missing
            print(f"Can't open the app window ({e}).\n"
                  + ("Install Tkinter ('brew install python-tk') or use the command line:\n" if IS_MAC else
                     "Install Python from https://www.python.org (it includes Tkinter) or use the command line:\n"
                     if IS_WINDOWS else
                     "Install Tkinter ('sudo apt install python3-tk') or use the command line:\n") +
                  "  photo-dater --help", file=sys.stderr)
            return 2
        return photo_dater_gui.run(args[1] if len(args) > 1 else None)
    return main(args)


if __name__ == "__main__":
    sys.exit(entry_point())
