#!/usr/bin/env python3
"""Drives the real app window through a full session and takes screenshots.

    python3 tests/gui_smoke.py OUTPUT_DIR

Linux: run under a display (e.g. xvfb-run); screenshots need ImageMagick's `import`.
macOS: screenshots use `screencapture`. Windows: screenshots need Pillow (pip install pillow).
Opens sample photos, previews, re-dates the ones whose date doesn't match their name,
types a date for one, excludes one, writes, checks the files, then undoes via the backups.
Also checks selecting with the keyboard, and leaving folders out.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # print ✓ and photo names on Windows consoles too
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import photo_dater as core  # noqa: E402
import photo_dater_gui as g  # noqa: E402
from smoke_test import JPEG, PNG, PHOTOS  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
OUT.mkdir(parents=True, exist_ok=True)
results = []


def log(*a):
    print(*a, flush=True)


def check(what, ok):
    log(("PASS  " if ok else "FAIL  ") + what)
    results.append(ok)


def shot(root, name):
    root.update()
    root.after(300)
    root.update()
    path = OUT / f"{name}.png"
    if core.IS_MAC:
        subprocess.run(["screencapture", "-x", str(path)])
    elif core.IS_WINDOWS:
        try:
            from PIL import ImageGrab
            ImageGrab.grab().save(path)
        except Exception as e:  # noqa: BLE001 - no Pillow, or no desktop to capture
            log("screenshot failed:", e)
    else:
        subprocess.run(["import", "-window", "root", str(path)])
    log("screenshot:", path if path.exists() else "(not available)")


# Answer dialogs automatically
g.messagebox.askokcancel = lambda t, m, **k: (log("CONFIRM:", m.replace("\n", " | ")), True)[1]
g.messagebox.askyesno = lambda t, m, **k: (log("CONFIRM:", m.replace("\n", " | ")), True)[1]
g.messagebox.showinfo = lambda t, m, **k: log("INFO:", m)
g.messagebox.showwarning = lambda t, m, **k: log("WARNING:", m)
g.messagebox.showerror = lambda t, m, **k: log("ERROR:", m)


class AutoDateDialog(g.SetDateDialog):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.after(400, self._fill)

    def _fill(self):
        self.year.set("1998")
        self.month.set("July")
        self.after(400, lambda: (shot(self.master, "2-set-date-dialog"), self.ok()))


g.SetDateDialog = AutoDateDialog
TEST_DIALOGS = []


class CapturedResults(g.TestResultsDialog):
    def __init__(self, parent, results, test_dir):
        super().__init__(parent, results, test_dir)
        TEST_DIALOGS.append((self, results, test_dir))


g.TestResultsDialog = CapturedResults
FINISHED = []
REPORTS = Path(tempfile.mkdtemp()) / "reports"
core.reports_folder = lambda: REPORTS   # keep test reports out of ~/Documents


class CapturedFinished(g.FinishedDialog):
    def __init__(self, parent, c, report):
        super().__init__(parent, c, report)
        FINISHED.append((self, c, report))


g.FinishedDialog = CapturedFinished


class AutoExcludeDialog(g.ExcludeDialog):
    """Leaves out one folder by name and one by path, as if typed in."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.after(400, self._fill)

    clear = False   # set to take everything off the list instead

    def _fill(self):
        if self.clear:
            self.box.selection_set(0, "end")
            self.remove()
            self.after(200, self.ok)
            return
        self.name.set("Not this one")  # added by mistake, then removed
        self.add_name()
        self.box.selection_set(0)
        self.box.event_generate("<<ListboxSelect>>")
        self.update()
        check("Remove is enabled when a left-out folder is selected",
              str(self.remove_btn.cget("state")) == "normal" and self.box.curselection() == (0,))
        self.remove_btn.invoke()
        check("Remove takes the selected folder off the list", self.items == [] and self.box.size() == 0)
        self.name.set("1980S SCANS")   # a name matches whatever its case
        self.add_name()
        self.name.set("sub/1987")      # a path inside the photos folder
        self.after(400, lambda: (shot(self.master, "5-leave-out-folders"), self.ok()))


g.ExcludeDialog = AutoExcludeDialog

tmp = tempfile.mkdtemp()
g.SETTINGS = Path(tmp) / "settings.json"   # start from the default settings, and leave the real ones alone
# A fake "latest release" that's newer than this version, so the update banner should appear
# (and the test never contacts GitHub).
_rel = Path(tmp) / "latest.json"
_rel.write_text(json.dumps({"tag_name": "v99.0.0", "html_url": "https://example.invalid/release", "assets": [
    {"name": n, "size": 1, "browser_download_url": "https://example.invalid/" + n}
    for n in ("photo-dater_99.0.0_all.deb", "PhotoDater-99.0.0-mac.dmg", "PhotoDater-99.0.0-windows-setup.exe")]}))
os.environ["PHOTO_DATER_UPDATE_URL"] = _rel.resolve().as_uri()
folder = Path(tmp) / "photos"
et = core.find_exiftool()
assert et, "ExifTool not found (set PHOTO_DATER_EXIFTOOL)"
for name, tags in PHOTOS.items():
    p = folder / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(PNG if name.endswith(".png") else JPEG)
    if tags:
        subprocess.run([*et, "-q", "-overwrite_original", *[f"-{k}={v}" for k, v in tags.items()], str(p)], check=True)


def tag(name, key):
    out = subprocess.run([*et, "-json", "-G0", "-EXIF:all", "-IPTC:all", "-PNG:all", str(folder / name)],
                         capture_output=True, text=True).stdout
    return json.loads(out)[0].get(key)


real_app = g.App


def App(root):
    app = real_app(root)
    app.exclude = []
    root.geometry(g.fit_to_screen(root, "1120x900+20+40"))
    app.use_folders.set(True)
    app.fix_mismatched.set(False)   # walk through choosing them by hand; the default is checked in smoke_test
    app.local_copies.set(True)      # write via local copies here (the normal mode is covered by smoke_test)

    def find(name):
        return next(str(i) for i, r in enumerate(app.rows) if r["rel"] == name)

    def wait(cond, then):
        root.after(150, lambda: then() if cond() else wait(cond, then))

    def keys(*seq):
        app.tree.focus_force()
        root.update()
        for k in seq:
            app.tree.event_generate(k)
        root.update()
        return [app.rows[int(i)]["rel"] for i in app.tree.selection()]

    def step1():
        check("preview listed all photos", len(app.rows) == len(PHOTOS))
        shown = app.tree.get_children()
        names = [app.rows[int(i)]["rel"] for i in shown]
        check("Home selects the first photo", keys("<Home>") == names[:1])
        check("Shift+Down extends the selection", keys("<Shift-Down>", "<Shift-Down>") == names[:3])
        check("Ctrl+Down extends it too", keys("<Control-Down>") == names[:4])
        check("Shift+Up shrinks it again", keys("<Shift-Up>") == names[:3])
        check("Down on its own selects just the next photo", keys("<Down>") == names[3:4])
        page = keys("<Home>", "<Shift-Next>")
        check("Shift+Page Down extends the selection by a page", len(page) > 1 and page == names[:len(page)])
        check("Shift+End extends it to the last photo", keys("<Shift-End>") == names)
        back = keys("<End>", "<Control-Prior>")
        check("Ctrl+Page Up extends it back from the end", len(back) > 1 and back == names[-len(back):])
        app.tree.selection_set(())
        app.filter.set("Already dated")
        app.change_view()
        root.update()
        app.hint_action()  # "Select the N that don't match their name"
        picked = sorted(app.rows[int(i)]["rel"] for i in app.tree.selection())
        check("mismatch button selects the 3 wrong dates",
              picked == ["1933 nurse Smith 2.jpeg", "1998 scan.jpg", "2012 party.png"])
        app.redo_selected()
        app.tree.selection_set(find("1998 scan.jpg"))
        shot(root, "1-redo-preview")
        app.filter.set("No date yet")
        app.change_view()
        app.tree.selection_set(find("IMG_1998.JPG"))
        root.update()
        app.set_date_selected()
        app.tree.selection_set(find("2011 edited.jpg"))
        root.update()
        app.exclude_selected()
        app.filter.set("Will change")
        app.change_view()
        root.update()
        check("write button counts 8 photos", "8 photos" in app.write_btn.cget("text"))
        shot(root, "3-will-change")
        app.test_copies()   # "Test on copies" first
        wait(lambda: not app.busy and TEST_DIALOGS, step_tested)

    def step_tested():
        dialog, results, test_dir = TEST_DIALOGS[-1]
        types = sorted(r["type"] for r in results)
        check("test copied one photo per type and change (JPEG, JPEG re-date, PNG)",
              types == ["JPEG", "JPEG", "PNG"] and len(list(Path(test_dir).iterdir())) == 3)
        check("all test copies came out as previewed", all(r["ok"] for r in results))
        check("test left the original photos untouched",
              tag("1998 Christmas.jpg", "EXIF:DateTimeOriginal") is None
              and tag("1998 scan.jpg", "EXIF:DateTimeOriginal") == "2015:03:03 09:00:00"
              and not list(folder.rglob("*_original")))
        shot(root, "3b-test-results")
        dialog.destroy()
        import shutil
        shutil.rmtree(test_dir, ignore_errors=True)  # don't leave test folders in ~/Pictures
        app.write()
        wait(lambda: not app.busy, step2)

    def step2():
        check("re-dated from name", tag("1998 scan.jpg", "EXIF:DateTimeOriginal") == "1998:01:01 12:00:00")
        check("IPTC date replaced too", tag("1998 scan.jpg", "IPTC:DateCreated") == "1998:01:01")
        check("typed date written", tag("IMG_1998.JPG", "EXIF:DateTimeOriginal") == "1998:07:01 12:00:00")
        check("1880s tintype dated 1880, not 1980 from its folder",
              tag("sub/1980s scans/1880s c Unidentified girl (probably a Smith ancestor) tintype photo 1.jpg", "EXIF:DateTimeOriginal") == "1880:01:01 12:00:00")
        check("excluded photo untouched", tag("2011 edited.jpg", "EXIF:DateTimeOriginal") is None)
        check("matching date untouched", tag("2005-06 ok.jpg", "EXIF:DateTimeOriginal") == "2005:06:14 15:00:00")
        dialog, c, report = FINISHED[-1]
        check("finished window counts 5 dated + 3 re-dated, all 8 checked afterwards",
              c["written"] == 5 and c["redone"] == 3 and c["verified"] == 8)
        html = report.read_text(encoding="utf-8") if report and report.exists() else ""
        check("report saved automatically (page + spreadsheet)",
              bool(html) and report.with_suffix(".csv").exists() and "Re-dated (existing date replaced)" in html)
        shot(root, "4-finished")
        dialog.destroy()
        shot(root, "4-done")
        app.restore_backups()
        wait(lambda: not app.busy, lambda: root.after(1500, lambda: wait(lambda: not app.busy, step3)))

    def step3():
        check("undo restored the original date", tag("1998 scan.jpg", "EXIF:DateTimeOriginal") == "2015:03:03 09:00:00")
        check("undo removed the backups", not list(folder.rglob("*_original")))
        app.overrides.clear()
        app.preview()
        wait(lambda: not app.busy, step3b)

    def step3b():
        app.edit_exclude()   # AutoExcludeDialog leaves out "1980s scans" and "sub/1987"
        check("left-out folders are shown in the options", app.exclude == ["1980S SCANS", "sub/1987"]
              and app.exclude_label.cget("text") == "1980S SCANS, sub/1987")
        rels = [r["rel"] for r in app.rows]
        check("leaving folders out takes their photos off the preview straight away",
              not app.busy and len(rels) == len(PHOTOS) - 2 and not any(r.startswith("sub") for r in rels)
              and "Preview again" not in app.summary.cget("text")
              and "Took 2 photos in 2 left-out folders off the list" in app.status.cget("text")
              and str(app.write_btn.cget("state")) == "normal")
        shot(root, "6-folders-left-out")
        app.preview()
        wait(lambda: not app.busy, step4)

    def step4():
        rels = [r["rel"] for r in app.rows]
        check("photos in left-out folders aren't listed",
              len(rels) == len(PHOTOS) - 2 and not any(r.startswith("sub") for r in rels))
        check("status says how many folders were left out", "2 folders left out" in app.status.cget("text"))
        AutoExcludeDialog.clear = True
        app.edit_exclude()   # takes both off the list again
        check("no longer leaving folders out previews again by itself", app.exclude == [] and app.busy)
        wait(lambda: not app.busy, step5)

    def step5():
        check("...and lists their photos again", len(app.rows) == len(PHOTOS)
              and "Preview again" not in app.summary.cget("text"))
        app.close()

    def step0():
        check("update banner offers the newer version",
              app.banner.winfo_ismapped() and "99.0.0 is available" in app.banner_text.cget("text"))
        step1()

    # wait for the preview, and for the update check (it starts 1.5 s after opening)
    started = __import__("time").time()
    wait(lambda: bool(app.rows) and not app.busy and (app.banner.winfo_ismapped()
                                                     or __import__("time").time() - started > 15), step0)
    root.after(120000, lambda: (log("TIMED OUT"), results.append(False), root.destroy()))
    return app


g.App = App
g.run(str(folder))
log(f"\n{'ALL PASSED' if results and all(results) else 'SOME FAILED'}")
sys.exit(0 if results and all(results) else 1)
