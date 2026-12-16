#!/usr/bin/env python3
"""End-to-end test: makes sample photos, runs photo-dater on them, then checks the metadata.

    python3 tests/smoke_test.py                                   # tests photo_dater.py from source
    python3 tests/smoke_test.py "mac/dist/Photo Dater.app/Contents/MacOS/Photo Dater"   # tests the Mac app
    python tests/smoke_test.py "windows/dist/Photo Dater/photo-dater.exe"               # tests the Windows app

Needs ExifTool to set up and check the photos (set TEST_EXIFTOOL=/path/to/exiftool if it isn't
installed; the app under test still finds its own). Exits non-zero on any failure.
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # print ✓ and photo names on Windows consoles too
sys.path.insert(0, str(ROOT))
import photo_dater as core  # noqa: E402

JPEG = base64.b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAIAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDDooorwT9AP//Z")
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFElEQVR4nGM8YaPBgA0wYRUdtBIA77ABPOi/LYYAAAAASUVORK5CYII=")

PHOTOS = {  # name: tags it already has
    "1998 Christmas.jpg": {},
    "1998 scan.jpg": {"EXIF:DateTimeOriginal": "2015:03:03 09:00:00", "IPTC:DateCreated": "2015:03:03"},
    "2005-06 ok.jpg": {"EXIF:DateTimeOriginal": "2005:06:14 15:00:00"},
    "2012 party.png": {"PNG:CreationTime": "2019:01:01 00:00:00"},
    "2011 edited.jpg": {"EXIF:ModifyDate": "2014:08:08 10:00:00"},
    "IMG_1998.JPG": {},
    "sub/1987/party.jpg": {},
    # a 1933 photo where other software stored a 2007 "Date Created": must be corrected from the name
    "1933 nurse Smith 2.jpeg": {"XMP-photoshop:DateCreated": "2007:04:05 11:28:00", "EXIF:ModifyDate": "2007:04:05 11:28:00"},
    # phone photo named in UTC just before midnight, dated half an hour later locally: that's a match
    "IMG_20150612_235959.jpg": {"EXIF:DateTimeOriginal": "2015:06:13 00:30:00"},
    # a scan saved by Photoshop Elements: it stamps the scan date as "created", which is NOT a date taken
    "1969 09 Brighton beach donkeys.jpg": {"XMP-xmp:CreateDate": "2026:02:19 22:28:10", "EXIF:ModifyDate": "2026:02:19 22:28:10",
                                            "XMP-xmp:CreatorTool": "Adobe Photoshop Elements 19.0 (Windows)"},
    # a year before 1900 in the name must win over a different year in the folder name
    "sub/1980s scans/1880s c Unidentified girl (probably a Smith ancestor) tintype photo 1.jpg": {},
}
failures = []


def check(what, ok):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        failures.append(what)


def main() -> int:
    argv = sys.argv[1:]
    local = "--local-copies" in argv   # run the real write in "work on local copies" mode
    argv = [a for a in argv if a != "--local-copies"]
    app = argv or [sys.executable, str(ROOT / "photo_dater.py")]
    if local:
        print("(writing in --local-copies mode)")
    test_et = os.environ.get("TEST_EXIFTOOL")
    et = (([test_et] if test_et.lower().endswith(".exe") else ["perl", test_et]) if test_et
          else core.find_exiftool())
    env = {k: v for k, v in os.environ.items() if k != "PHOTO_DATER_EXIFTOOL"}  # app must find its own
    if not et:
        print("ExifTool is needed to run this test")
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "photos"
        for name, tags in PHOTOS.items():
            p = folder / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(PNG if name.endswith(".png") else JPEG)
            if tags:
                subprocess.run([*et, "-q", "-overwrite_original", *[f"-{k}={v}" for k, v in tags.items()], str(p)],
                               check=True)
        report = Path(tmp) / "report.csv"

        def run(*args):
            r = subprocess.run([*app, str(folder), "--report", str(report), *args],
                               capture_output=True, text=True, encoding="utf-8", env=env)
            return r.returncode, r.stdout + r.stderr

        def tags(name):
            out = subprocess.run([*et, "-json", "-G0", "-EXIF:all", "-IPTC:all", "-PNG:all", "-XMP:all",
                                  str(folder / name)], capture_output=True, text=True).stdout
            return json.loads(out)[0]

        rc, out = run("--preview", "--use-folder-names")
        print(out)
        check("preview exits cleanly", rc == 0)
        check("preview finds 5 photos to date", "5 photos will get a date" in out)
        check("preview corrects the 3 dates that don't match their name, by default",
              "3 photos already have a date that will be REPLACED" in out and "--keep-mismatched" in out)
        rc2, out2 = run("--preview", "--use-folder-names", "--keep-mismatched")
        check("--keep-mismatched leaves them alone", rc2 == 0 and "REPLACED" not in out2
              and "3 of them have a date that doesn't match" in out2)
        check("preview changes nothing", not tags("1998 Christmas.jpg").get("EXIF:DateTimeOriginal"))
        rc3, out3 = run("--preview", "--use-folder-names", "--exclude", "1980S scans", "--exclude", "sub/1987")
        check("--exclude leaves out a folder by name (any case) and one by path",
              rc3 == 0 and "Left out 2 folders" in out3 and "3 photos will get a date" in out3
              and "party.jpg" not in out3 and "tintype" not in out3)
        # the same share reached by another path (KDE mounts network folders under
        # /run/user/1000/kio-fuse-XXXXXX/..., and XXXXXX changes each session); extra spaces in a name
        other_route = Path(tmp) / "kio-fuse-old" / "smb" / "nas" / "photos" / "sub" / "1987"
        rc4, out4 = run("--preview", "--use-folder-names", "--exclude", "1980s  scans ", "--exclude", str(other_route))
        check("--exclude also works for the folder reached by another path, and ignores extra spaces",
              rc4 == 0 and "Left out 2 folders" in out4 and "3 photos will get a date" in out4
              and "party.jpg" not in out4 and "tintype" not in out4 and "no such folder" not in out4)

        test_dir = Path(tmp) / "test copies"
        rc, out = run("--test", str(test_dir), "--redo-mismatched", "--use-folder-names")
        print(out)
        copies = sorted(p.name for p in test_dir.iterdir()) if test_dir.is_dir() else []
        check("--test exits cleanly and says all copies came out as previewed",
              rc == 0 and "came out exactly as previewed" in out)
        check("--test made one copy per file type and change (JPEG new, JPEG re-date, PNG re-date)",
              len(copies) == 3 and sum(c.endswith(".png") for c in copies) == 1)
        t = json.loads(subprocess.run([*et, "-json", "-G0", "-EXIF:DateTimeOriginal", str(test_dir)],
                                      capture_output=True, text=True).stdout or "[]")
        check("--test copies have their new dates", len(t) == 3 and all(x.get("EXIF:DateTimeOriginal") for x in t))
        check("--test left the originals untouched",
              not tags("1998 Christmas.jpg").get("EXIF:DateTimeOriginal")
              and tags("1998 scan.jpg").get("EXIF:DateTimeOriginal") == "2015:03:03 09:00:00"
              and not list(folder.rglob("*_original")))

        work_before = set(Path(tempfile.gettempdir()).glob("photo-dater-work-*"))
        rc, out = run("--apply", "--redo-mismatched", "--use-folder-names",
                      "--report-dir", str(Path(tmp) / "reports"), *(["--local-copies"] if local else []))
        print(out)
        check("apply exits cleanly", rc == 0)
        reports = sorted((Path(tmp) / "reports").glob("Photo Dater report *"))
        page = next((p for p in reports if p.suffix == ".html"), None)
        html = page.read_text(encoding="utf-8") if page else ""
        check("report saved after writing (page + spreadsheet)",
              {p.suffix for p in reports} == {".html", ".csv"} and "Report saved:" in out)
        check("report shows what changed", "Re-dated (existing date replaced)" in html
              and "1998-01-01 12:00" in html and "2015-03-03 09:00" in html)
        t = tags("1998 Christmas.jpg")
        check("undated photo got its year", t.get("EXIF:DateTimeOriginal") == "1998:01:01 12:00:00"
              and str(t.get("XMP:DateCreated")) == "1998")
        t = tags("1998 scan.jpg")
        check("mismatched photo was re-dated (EXIF + IPTC)",
              t.get("EXIF:DateTimeOriginal") == "1998:01:01 12:00:00" and t.get("IPTC:DateCreated") == "1998:01:01")
        check("PNG creation time re-dated", tags("2012 party.png").get("PNG:CreationTime") == "2012:01:01 12:00:00")
        check("matching date left alone", tags("2005-06 ok.jpg").get("EXIF:DateTimeOriginal") == "2005:06:14 15:00:00")
        t = tags("2011 edited.jpg")
        check("edit date kept, date taken added", t.get("EXIF:ModifyDate") == "2014:08:08 10:00:00"
              and t.get("EXIF:DateTimeOriginal") == "2011:01:01 12:00:00")
        check("camera number not used as a year", not tags("IMG_1998.JPG").get("EXIF:DateTimeOriginal"))
        check("folder name used for year", tags("sub/1987/party.jpg").get("EXIF:DateTimeOriginal", "").startswith("1987"))
        t = tags("sub/1980s scans/1880s c Unidentified girl (probably a Smith ancestor) tintype photo 1.jpg")
        check("1880s tintype dated 1880 from its name, not 1980 from its folder",
              t.get("EXIF:DateTimeOriginal") == "1880:01:01 12:00:00" and str(t.get("XMP:DateCreated")) == "1880")
        t = tags("1969 09 Brighton beach donkeys.jpg")
        check("Photoshop Elements scan dated Sept 1969 from '1969 09', scan date kept",
              t.get("EXIF:DateTimeOriginal") == "1969:09:01 12:00:00" and str(t.get("XMP:DateCreated")) == "1969:09"
              and str(t.get("XMP:CreateDate", "")).startswith("2026:02:19"))
        t = tags("1933 nurse Smith 2.jpeg")
        check("1933 photo with a 2007 'Date Created' corrected to 1933; its edit date kept",
              t.get("EXIF:DateTimeOriginal") == "1933:01:01 12:00:00" and str(t.get("XMP:DateCreated")) == "1933"
              and t.get("EXIF:ModifyDate") == "2007:04:05 11:28:00")
        check("phone photo dated just after midnight (within a day of its name) left alone",
              tags("IMG_20150612_235959.jpg").get("EXIF:DateTimeOriginal") == "2015:06:13 00:30:00")
        check("every written photo was checked afterwards",
              "Checked afterwards: 8 photos read back - all have the date taken their filename says." in out)
        check("backups were made", len(list(folder.rglob("*_original"))) == 8)
        check("nothing left behind (no temporary files next to the photos, no work folders)",
              not list(folder.rglob("*.photo-dater-tmp"))
              and set(Path(tempfile.gettempdir()).glob("photo-dater-work-*")) == work_before)

        rc, out = run("--preview", "--use-folder-names")
        check("second run has nothing to change", rc == 0 and "Nothing to change" in out)

    print(f"\n{'ALL PASSED' if not failures else str(len(failures)) + ' FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
