"""Photo Dater desktop app (Tkinter). Start it with `photo-dater` (or `photo-dater --gui FOLDER`)."""

from __future__ import annotations

import datetime as dt
import json
import os
import queue
import shutil
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import photo_dater as core
import updater

APP_NAME = "Photo Dater"
IS_MAC = core.IS_MAC
IS_WINDOWS = core.IS_WINDOWS
if IS_MAC:
    SETTINGS = Path.home() / "Library" / "Application Support" / "Photo Dater" / "settings.json"
elif IS_WINDOWS:
    SETTINGS = Path(os.environ.get("APPDATA", Path.home())) / "Photo Dater" / "settings.json"
else:
    SETTINGS = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "photo-dater" / "settings.json"
BASE = 13 if IS_MAC else 10   # macOS fonts are measured differently; keep text a comfortable size
CMD = "⌘" if IS_MAC else "Ctrl"
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

STATUS = {  # row action -> (what the user sees, colour)
    "will write": ("Will be dated", "#1a5fb4"),
    "will redo": ("Will be re-dated", "#813d9c"),
    "already dated": ("Has a date", "#5e5c64"),
    "skipped": ("Can't be dated", "#c64600"),
    "excluded": ("Won't change", "#9a9996"),
    "written": ("Dated ✓", "#26a269"),
    "redone": ("Re-dated ✓", "#26a269"),
    "FAILED": ("Failed", "#c01c28"),
}
CHANGING = {"will write", "will redo", "written", "redone", "FAILED"}

# The views along the top of the list
FILTERS = {
    "No date yet": lambda r: not r["existing"],
    "Already dated": lambda r: bool(r["existing"]),
    "Date doesn't match name": lambda r: bool(r["existing"]) and r["mismatch"],
    "Will change": lambda r: r["action"] in CHANGING,
}
HINTS = {
    "No date yet": "Photos with no date. Blue ones get the date from their name. "
                   "For orange ones, select them and click “Set date…”.",
    "Already dated": "These already have a date and are left alone. To replace a date, "
                     "select photos and click “Redo from name” or “Set date…”.",
    "Date doesn't match name": "These have a date that's different from their filename (e.g. a 1933 photo "
                               "dated 2007). With “Correct dates that don't match the filename” on, they're "
                               "re-dated from the name; use “Don't change” to keep one as it is.",
    "Will change": "Everything that will be written when you click “Write changes”. Not sure? Click "
                   "“Test on copies” first: it tries one photo of each type on copies and leaves your photos alone.",
}


def plural(n: int, word: str, words: str | None = None) -> str:
    return f"{n} {word if n == 1 else (words or word + 's')}"


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(data, indent=2))
    except OSError:
        pass


def ask_folder(parent: tk.Tk, initial: str, title: str = "Choose your photos folder") -> str:
    """Use the desktop's own folder picker (shows network/NAS locations) when available."""
    start = initial if initial and Path(initial).is_dir() else str(Path.home())
    if IS_MAC or IS_WINDOWS:  # the native chooser; NAS shares appear under Locations / Network
        return filedialog.askdirectory(parent=parent, initialdir=start, title=title) or ""
    if shutil.which("zenity"):
        r = subprocess.run(["zenity", "--file-selection", "--directory",
                            f"--title={title}", f"--filename={start}/"],
                           capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""
    if shutil.which("kdialog"):
        r = subprocess.run(["kdialog", "--getexistingdirectory", start,
                            "--title", title], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""
    return filedialog.askdirectory(parent=parent, initialdir=start, title=title) or ""


def find_backups(folder: Path) -> list[Path]:
    found = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(core.SKIP_DIR_PREFIXES)]
        found += [Path(dirpath) / f for f in filenames if f.endswith("_original")]
    return found


def fit_to_screen(root: tk.Tk, geometry: str) -> str:
    """Shrink a 'WxH[+X+Y]' geometry so the whole window fits on this screen (laptops, small displays)."""
    import re
    m = re.match(r"(\d+)x(\d+)(?:([+-]\d+)([+-]\d+))?", geometry or "")
    if not m:
        return "1120x900"
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = min(int(m.group(1)), sw - 40), min(int(m.group(2)), sh - (110 if IS_MAC else 80))
    x = min(max(int(m.group(3) or 20), 0), max(sw - w, 0))
    y = min(max(int(m.group(4) or 30), 0), max(sh - h - 40, 0))
    return f"{w}x{h}+{x}+{y}"


class SetDateDialog(tk.Toplevel):
    """Ask for a year, and optionally a month and day."""

    def __init__(self, parent, count: int, year: int, opts: core.Options):
        super().__init__(parent)
        self.title("Set date")
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        self.opts = opts
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"Set the date for {plural(count, 'photo')}",
                  font=("TkDefaultFont", BASE + 2, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Only the year is needed. Add the month and day if you know them.",
                  foreground="#555").grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 12))

        self.year = tk.StringVar(value=str(year))
        self.month = tk.StringVar(value="(don't know)")
        self.day = tk.StringVar(value="(don't know)")
        ttk.Label(f, text="Year:").grid(row=2, column=0, sticky="w", pady=3)
        ys = ttk.Spinbox(f, from_=core.MIN_YEAR, to=core.MAX_YEAR, textvariable=self.year, width=8)
        ys.grid(row=2, column=1, sticky="w")
        ttk.Label(f, text="Month:").grid(row=3, column=0, sticky="w", pady=3)
        ttk.Combobox(f, values=["(don't know)"] + MONTHS, textvariable=self.month, state="readonly",
                     width=14).grid(row=3, column=1, sticky="w")
        ttk.Label(f, text="Day:").grid(row=4, column=0, sticky="w", pady=3)
        self.day_box = ttk.Combobox(f, values=["(don't know)"] + [str(d) for d in range(1, 32)],
                                    textvariable=self.day, state="disabled", width=14)
        self.day_box.grid(row=4, column=1, sticky="w")
        self.summary = ttk.Label(f, text="", foreground="#1a5fb4")
        self.summary.grid(row=5, column=0, columnspan=2, sticky="w", pady=(12, 0))
        b = ttk.Frame(f)
        b.grid(row=6, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        self.ok_btn = ttk.Button(b, text="Use this date", command=self.ok)
        self.ok_btn.pack(side="right", padx=8)
        for v in (self.year, self.month, self.day):
            v.trace_add("write", lambda *a: self.update_summary())
        self.update_summary()
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        ys.focus_set()
        ys.selection_range(0, "end")
        self.update_idletasks()  # centre over the main window
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.wait_visibility()
        self.grab_set()

    def value(self) -> core.Found | None:
        try:
            y = int(self.year.get())
        except ValueError:
            return None
        m = MONTHS.index(self.month.get()) + 1 if self.month.get() in MONTHS else 0
        d = int(self.day.get()) if m and self.day.get().isdigit() else 0
        t = self.opts.default_time
        try:
            when = dt.datetime(y, m or self.opts.default_month, d or self.opts.default_day,
                               t.hour, t.minute, t.second)
        except ValueError:
            return None
        if not (core.MIN_YEAR <= y <= core.MAX_YEAR):
            return None
        precision = "day" if d else "month" if m else "year"
        return core.Found(when, precision, "typed in")

    def update_summary(self):
        self.day_box.config(state="readonly" if self.month.get() in MONTHS else "disabled")
        f = self.value()
        if not f:
            self.summary.config(text="That isn't a valid date.", foreground="#c01c28")
            self.ok_btn.config(state="disabled")
            return
        known = {"year": "only the year is known", "month": "year and month known",
                 "day": "exact day known"}[f.precision]
        self.summary.config(text=f"Will be set to {f.when.day} {MONTHS[f.when.month - 1]} {f.when.year}, "
                                 f"{f.when:%H:%M}  ({known})", foreground="#1a5fb4")
        self.ok_btn.config(state="normal")

    def ok(self):
        if self.value():
            self.result = self.value()
            self.destroy()


class ExcludeDialog(tk.Toplevel):
    """Edit the list of folders to leave out: folders picked from the photos folder, or names like Screenshots."""

    def __init__(self, parent, exclude: list[str], photos_folder: str):
        super().__init__(parent)
        self.title("Leave out folders")
        self.transient(parent)
        self.result = None
        self.photos = Path(photos_folder).expanduser() if photos_folder else None
        self.items = list(exclude)
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Leave out these folders", font=("TkDefaultFont", BASE + 2, "bold")).pack(anchor="w")
        ttk.Label(f, wraplength=520, justify="left", foreground="#555", text=(
            "Photos in these folders, and in the folders inside them, aren't checked or changed. "
            "Add a folder from your photos folder, or type a folder name to leave out every folder with "
            "that name (for example Screenshots, or *edits* for any name containing “edits”).")
                  ).pack(anchor="w", pady=(2, 10))
        mid = ttk.Frame(f)
        mid.pack(fill="both", expand=True)
        self.box = tk.Listbox(mid, height=8, width=60, selectmode="extended", activestyle="none",
                              font=("TkDefaultFont", BASE))
        self.box.pack(side="left", fill="both", expand=True)
        side = ttk.Frame(mid)
        side.pack(side="left", fill="y", padx=(8, 0))
        ttk.Button(side, text="Add folder…", command=self.add_folder).pack(fill="x")
        self.remove_btn = ttk.Button(side, text="Remove", command=self.remove)
        self.remove_btn.pack(fill="x", pady=(6, 0))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(10, 0))
        ttk.Label(row, text="Folder name:").pack(side="left")
        self.name = tk.StringVar()
        ent = ttk.Entry(row, textvariable=self.name)
        ent.pack(side="left", fill="x", expand=True, padx=8)
        ent.bind("<Return>", lambda e: (self.add_name(), "break")[1])
        ttk.Button(row, text="Add name", command=self.add_name).pack(side="left")
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(14, 0))
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(b, text="OK", style="Primary.TButton", command=self.ok).pack(side="right", padx=8)
        self.box.bind("<<ListboxSelect>>", lambda e: self.update_remove())
        self.box.bind("<Button-1>", lambda e: self.box.focus_set(), add="+")   # so Delete works after a click
        for key in ("<Delete>", "<BackSpace>"):
            self.box.bind(key, lambda e: self.remove())
        self.bind("<Escape>", lambda e: self.destroy())
        self.refresh()
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.wait_visibility()
        self.grab_set()
        ent.focus_set()

    def refresh(self):
        self.box.delete(0, "end")
        for e in self.items:
            self.box.insert("end", core.describe_exclusion(e, self.photos))
        self.update_remove()

    def update_remove(self):
        self.remove_btn.config(state="normal" if self.box.curselection() else "disabled")

    def add(self, entry: str):
        entry = entry.strip()
        if entry and entry not in self.items:
            self.items.append(entry)
        self.refresh()

    def add_folder(self):
        start = str(self.photos) if self.photos and self.photos.is_dir() else ""
        path = ask_folder(self, start, "Choose a folder to leave out")
        if not path:
            return
        path = os.path.normpath(path)
        if self.photos and self.photos.is_dir():
            same = core.same_folder_in(self.photos, path)
            if same is None:
                messagebox.showwarning(
                    "Leave out folders",
                    f"“{path}” isn't inside your photos folder ({self.photos}), so leaving it out "
                    f"wouldn't change anything.\n\nTo leave out every folder called "
                    f"“{Path(path).name}”, type its name under Folder name and click Add name.", parent=self)
                self.name.set(Path(path).name)
                return
            path = os.path.normpath(str(same))
        self.add(path)

    def add_name(self):
        name = self.name.get().strip().strip("/\\")
        if name:
            self.add(name)
            self.name.set("")

    def remove(self):
        for i in sorted(self.box.curselection(), reverse=True):
            del self.items[i]
        self.refresh()

    def ok(self):
        if self.name.get().strip():   # typed a name but didn't click Add name
            self.add_name()
        self.result = self.items
        self.destroy()


def open_in_file_manager(path: Path) -> None:
    """Open a folder, file or web address with the computer's own app for it."""
    if IS_WINDOWS:
        try:
            os.startfile(str(path))  # noqa: S606 - Explorer, the default photo viewer or browser
        except OSError:
            pass
        return
    opener = "open" if IS_MAC else "xdg-open"
    if shutil.which(opener):
        subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class TestResultsDialog(tk.Toplevel):
    """Shows how the test copies came out, with a button to open the test folder."""

    def __init__(self, parent, results: list[dict], test_dir: Path):
        super().__init__(parent)
        self.title("Test results")
        self.transient(parent)
        good = all(r["ok"] for r in results)
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=("✓  The test copies came out exactly as previewed" if good else
                           "✗  Some test copies did not come out as previewed"),
                  foreground="#26a269" if good else "#c01c28",
                  font=("TkDefaultFont", BASE + 2, "bold")).pack(anchor="w")
        ttk.Label(f, text="Your original photos have not been changed. The test copies are in:",
                  foreground="#555").pack(anchor="w", pady=(4, 0))
        ttk.Label(f, text=str(test_dir), font="TkFixedFont").pack(anchor="w", pady=(2, 10))

        box = tk.Text(f, height=min(16, 2 * len(results)), width=96, wrap="word", relief="flat",
                      background="#fafafa", padx=8, pady=6, font=("TkDefaultFont", BASE))
        box.tag_configure("ok", foreground="#26a269")
        box.tag_configure("bad", foreground="#c01c28")
        box.tag_configure("name", font=("TkDefaultFont", BASE, "bold"))
        for r in results:
            box.insert("end", f"{r['type']:<5}  ", "")
            box.insert("end", r["copy"].name, "name")
            box.insert("end", "\n      " + core.describe_test_result(r) + "\n", "ok" if r["ok"] else "bad")
        box.config(state="disabled")
        box.pack(fill="both", expand=True)

        ttk.Label(f, wraplength=640, justify="left", text=(
            "Open the test folder and look at the copies in your photo app (e.g. check the date they're sorted "
            "under). If they look right, close this and click “Write changes” to do all your photos."
            if good else
            "Don't write your real photos yet. The ✗ lines say which file types had problems; you can "
            "untick those photos with “Don't change”, or ask for help with the message shown.")
                  ).pack(anchor="w", pady=(10, 0))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(14, 0))
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Open test folder", command=lambda: open_in_file_manager(test_dir)).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")


class FinishedDialog(tk.Toplevel):
    """Summary shown when writing finishes, with a button to open the full report."""

    def __init__(self, parent, c: dict, report: Path | None):
        super().__init__(parent)
        self.title("Finished")
        self.transient(parent)
        f = ttk.Frame(self, padding=18)
        f.pack(fill="both", expand=True)
        bad = c["FAILED"]
        ttk.Label(f, text=("Finished - with some problems" if bad else "✓  Finished"),
                  foreground="#c01c28" if bad else "#26a269",
                  font=("TkDefaultFont", BASE + 4, "bold")).pack(anchor="w")
        grid = ttk.Frame(f)
        grid.pack(anchor="w", pady=(12, 8))
        lines = [("Dated", c["written"], "#26a269"), ("Re-dated (date replaced)", c["redone"], "#26a269"),
                 ("Failed", c["FAILED"], "#c01c28" if bad else None),
                 ("Couldn't be dated", c["skipped"], None),
                 ("Left alone", c["already dated"] + c["excluded"], None)]
        if c["verified"]:
            lines.append(("Checked afterwards: date taken confirmed", c["verified"], "#26a269"))
        for i, (label, n, colour) in enumerate(lines):
            ttk.Label(grid, text=str(n), font=("TkDefaultFont", BASE + 2, "bold"),
                      foreground=colour or "").grid(row=i, column=0, sticky="e", padx=(0, 10))
            ttk.Label(grid, text=label).grid(row=i, column=1, sticky="w")
        if bad:
            ttk.Label(f, wraplength=460, justify="left", foreground="#c01c28",
                      text="The photos that failed are listed with the reason in the report (and under "
                           "“Will change” in the main window). Everything else was written.").pack(anchor="w")
        if report:
            ttk.Label(f, text="A full report has been saved in:", foreground="#555").pack(anchor="w", pady=(10, 0))
            ttk.Label(f, text=str(report.parent), font="TkFixedFont").pack(anchor="w")
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(16, 0))
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        if report:
            ttk.Button(b, text="Show reports folder",
                       command=lambda: open_in_file_manager(report.parent)).pack(side="right", padx=8)
            ttk.Button(b, text="Open report", style="Primary.TButton",
                       command=lambda: open_in_file_manager(report)).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.exiftool = core.find_exiftool()
        self.events: queue.Queue = queue.Queue()
        self.rows: list[dict] = []
        self.planned_with: tuple | None = None   # settings the current preview was made with
        self.overrides: dict[str, tuple] = {}     # file -> the user's choice, kept across re-previews
        self.overrides_folder = ""
        self.busy = False
        s = load_settings()

        root.title(f"{APP_NAME} {core.version_string()}")
        root.geometry(fit_to_screen(root, s.get("geometry", "1120x900")))
        root.minsize(min(860, root.winfo_screenwidth() - 40), min(600, root.winfo_screenheight() - 80))
        style = ttk.Style(root)
        if not IS_MAC and "clam" in style.theme_names():  # macOS keeps its native look
            style.theme_use("clam")
        style.configure("Title.TLabel", font=("TkDefaultFont", BASE + 5, "bold"))
        style.configure("Summary.TLabel", font=("TkDefaultFont", BASE + 1))
        style.configure("Primary.TButton", font=("TkDefaultFont", BASE, "bold"))
        style.configure("Hint.TLabel", foreground="#3d3846", background="#f0efe9")
        style.configure("Hint.TFrame", background="#f0efe9")
        style.configure("Treeview", rowheight=24)
        style.configure("Horizontal.TProgressbar", background="#3584e4", troughcolor="#e6e6e6")

        # Update banner: hidden until a newer version is found
        self.update_info = None
        self.banner = tk.Frame(root, bg="#1a5fb4", padx=14, pady=8)
        self.banner_text = tk.Label(self.banner, bg="#1a5fb4", fg="white", anchor="w", justify="left",
                                    font=("TkDefaultFont", BASE, "bold"))
        self.banner_text.pack(side="left", fill="x", expand=True)
        self.banner_close = tk.Button(self.banner, text="✕", command=self.hide_banner, relief="flat",
                                      bg="#1a5fb4", fg="white", activebackground="#1c71d8", bd=0)
        self.banner_close.pack(side="right", padx=(8, 0))
        self.banner_update = ttk.Button(self.banner, text="Update now", command=self.start_update)
        self.banner_update.pack(side="right", padx=(8, 0))
        self.banner_notes = ttk.Button(self.banner, text="What's new", command=self.open_release_page)
        self.banner_notes.pack(side="right")

        outer = ttk.Frame(root, padding=14)
        outer.pack(fill="both", expand=True)
        self.outer = outer
        ttk.Label(outer, text=APP_NAME, style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, foreground="#555",
                  text="Adds the \"date taken\" to photos using the year or date in their filenames. "
                       "Nothing is changed until you click Write changes.").pack(anchor="w", pady=(2, 10))

        # Folder
        frow = ttk.Frame(outer)
        frow.pack(fill="x")
        ttk.Label(frow, text="Photos folder:").pack(side="left")
        self.folder = tk.StringVar(value=s.get("folder", ""))
        ent = ttk.Entry(frow, textvariable=self.folder)
        ent.pack(side="left", fill="x", expand=True, padx=8)
        ent.bind("<Return>", lambda e: self.preview())
        ttk.Button(frow, text="Choose…", command=self.choose).pack(side="left")

        # Options
        opt = ttk.LabelFrame(outer, text="Options", padding=10)
        opt.pack(fill="x", pady=10)
        self.use_folders = tk.BooleanVar(value=s.get("use_folders", True))
        self.backup = tk.BooleanVar(value=s.get("backup", True))
        self.file_time = tk.BooleanVar(value=s.get("file_time", False))
        self.videos = tk.BooleanVar(value=s.get("videos", False))
        self.fix_mismatched = tk.BooleanVar(value=s.get("fix_mismatched", True))
        self.check_updates = tk.BooleanVar(value=s.get("check_updates", True))
        self.local_copies = tk.BooleanVar(value=s.get("local_copies", False))
        self.month = tk.StringVar(value=s.get("month", "January"))
        self.day = tk.StringVar(value=str(s.get("day", 1)))
        ttk.Checkbutton(opt, variable=self.use_folders,
                        text="If a filename has no date, use the folder's name (e.g. Photos/1998/beach.jpg)"
                        ).grid(row=0, column=0, columnspan=4, sticky="w")
        yr = ttk.Frame(opt)
        yr.grid(row=1, column=0, columnspan=4, sticky="w", pady=4)
        ttk.Label(yr, text="When only the year is known, use the date:").pack(side="left")
        ttk.Spinbox(yr, from_=1, to=31, width=4, textvariable=self.day).pack(side="left", padx=(8, 4))
        ttk.Combobox(yr, values=MONTHS, textvariable=self.month, state="readonly", width=11).pack(side="left")
        ttk.Checkbutton(opt, variable=self.backup,
                        text="Keep a backup copy of each original (photo.jpg_original)").grid(row=2, column=0, sticky="w")
        ttk.Checkbutton(opt, variable=self.file_time,
                        text="Also set the file's modified date").grid(row=2, column=1, sticky="w", padx=20)
        ttk.Checkbutton(opt, variable=self.videos,
                        text="Include videos (mp4, mov)").grid(row=2, column=2, sticky="w", padx=20)
        ttk.Checkbutton(opt, variable=self.fix_mismatched,
                        text="Correct dates that don't match the filename (e.g. a “1933 …” photo dated 2007)"
                        ).grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Checkbutton(opt, variable=self.local_copies,
                        text="Work on local copies (faster for photos on a NAS): copy to this computer, "
                             "write the dates, then save back").grid(row=4, column=0, columnspan=4,
                                                                     sticky="w", pady=(4, 0))
        self.exclude: list[str] = [str(e) for e in s.get("exclude", []) if str(e).strip()]
        ex = ttk.Frame(opt)
        ex.grid(row=5, column=0, columnspan=4, sticky="we", pady=(4, 0))
        ttk.Label(ex, text="Leave out folders:").pack(side="left")
        self.exclude_label = ttk.Label(ex, text="", foreground="#555")
        self.exclude_label.pack(side="left", padx=(8, 8))
        ttk.Button(ex, text="Change…", command=self.edit_exclude).pack(side="left")
        ttk.Checkbutton(opt, variable=self.check_updates,
                        text="Check for new versions when Photo Dater opens").grid(row=6, column=0, columnspan=4,
                                                                                    sticky="w", pady=(4, 0))
        for v in (self.use_folders, self.videos, self.month, self.day, self.folder, self.fix_mismatched):
            v.trace_add("write", lambda *a: self.refresh_buttons())
        for v in (self.backup, self.file_time):
            v.trace_add("write", lambda *a: self.show_details())
        self.folder.trace_add("write", lambda *a: self.show_exclude())
        self.show_exclude()

        # Main actions
        act = ttk.Frame(outer)
        act.pack(fill="x")
        self.preview_btn = ttk.Button(act, text="1.  Preview", command=self.preview)
        self.preview_btn.pack(side="left")
        self.test_btn = ttk.Button(act, text="2.  Test on copies…", command=self.test_copies)
        self.test_btn.pack(side="left", padx=(8, 0))
        self.write_btn = ttk.Button(act, text="3.  Write changes", style="Primary.TButton", command=self.write)
        self.write_btn.pack(side="left", padx=8)
        self.summary = ttk.Label(outer, text="", style="Summary.TLabel")
        self.summary.pack(anchor="w", pady=(6, 0))

        # Views
        fil = ttk.Frame(outer)
        fil.pack(fill="x", pady=(12, 4))
        ttk.Label(fil, text="Show:").pack(side="left")
        self.filter = tk.StringVar(value="No date yet")
        self.filter_buttons = {}
        for name in FILTERS:
            b = ttk.Radiobutton(fil, text=name, value=name, variable=self.filter, command=self.change_view)
            b.pack(side="left", padx=6)
            self.filter_buttons[name] = b
        self.report_btn = ttk.Button(fil, text="Save report…", command=self.save_report)
        self.report_btn.pack(side="right")
        self.backups_btn = ttk.Menubutton(fil, text="Backups ▾")
        bm = tk.Menu(self.backups_btn, tearoff=False)
        bm.add_command(label="Undo all changes in this folder (put originals back)…", command=self.restore_backups)
        bm.add_command(label="Delete backups (keep the changes)…", command=self.delete_backups)
        self.backups_btn["menu"] = bm
        self.backups_btn.pack(side="right", padx=(0, 6))

        # Hint bar for the current view
        hint = ttk.Frame(outer, style="Hint.TFrame", padding=(10, 6))
        hint.pack(fill="x", pady=(2, 6))
        self.hint = ttk.Label(hint, text="", style="Hint.TLabel", wraplength=760, justify="left")
        self.hint.pack(side="left", fill="x", expand=True)
        self.hint_frame = hint
        hint.bind("<Configure>", lambda e: self.wrap_hint())
        self.hint_btn = ttk.Button(hint, text="", command=self.hint_action)

        # Toolbar for the selected photos
        tb = ttk.Frame(outer)
        tb.pack(fill="x", pady=(0, 4))
        self.sel_label = ttk.Label(tb, text="", width=16)
        self.sel_label.pack(side="left")
        self.redo_btn = ttk.Button(tb, text="↻  Redo from name", command=self.redo_selected)
        self.setdate_btn = ttk.Button(tb, text="✎  Set date…", command=self.set_date_selected)
        self.exclude_btn = ttk.Button(tb, text="⊘  Don't change", command=self.exclude_selected)
        self.reset_btn = ttk.Button(tb, text="↺  Undo my choice", command=self.reset_selected)
        for b in (self.redo_btn, self.setdate_btn, self.exclude_btn, self.reset_btn):
            b.pack(side="left", padx=(0, 6))

        # List + details
        split = ttk.PanedWindow(outer, orient="vertical")
        split.pack(fill="both", expand=True)
        tf = ttk.Frame(split)
        split.add(tf, weight=3)
        cols = ("file", "status", "current", "new", "note")
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", selectmode="extended")
        for c, title, w, stretch in [("file", "Photo", 300, True), ("status", "Status", 130, False),
                                     ("current", "Current date", 140, False), ("new", "New date", 140, False),
                                     ("note", "Note", 280, True)]:
            self.tree.heading(c, text=title, anchor="w")
            self.tree.column(c, width=w, stretch=stretch, anchor="w")
        ys = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(tf, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        for action, (_label, colour) in STATUS.items():
            self.tree.tag_configure(action, foreground=colour)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        self.tree.bind("<Double-1>", self.open_photo)
        right_clicks = ["<Button-2>", "<Button-3>", "<Control-Button-1>"] if IS_MAC else ["<Button-3>"]
        for ev in right_clicks:
            self.tree.bind(ev, self.context_menu)
        self.tree.bind("<Command-a>" if IS_MAC else "<Control-a>",
                       lambda e: (self.tree.selection_set(self.tree.get_children()), "break")[1])
        self.tree.bind("<Delete>", lambda e: self.exclude_selected())
        self.tree.bind("<BackSpace>", lambda e: self.exclude_selected())
        # Keyboard selection: arrows / Page Up / Page Down / Home / End move; with Shift or Ctrl held they
        # extend the selection, like Shift-click. (Tk's own keys only move one row, and Page Up/Down only scroll.)
        self.sel_anchor = self.sel_cursor = ""
        for key, step in (("Up", -1), ("Down", 1), ("Prior", "-page"), ("Next", "page"),
                          ("Home", "home"), ("End", "end")):
            self.tree.bind(f"<{key}>", lambda e, s=step: self.key_select(s, False))
            for mod in ("Shift", "Control"):
                self.tree.bind(f"<{mod}-{key}>", lambda e, s=step: self.key_select(s, True))
        self.tree.bind("<ButtonPress-1>", lambda e: self.click_select(e, False))
        self.tree.bind("<Shift-ButtonPress-1>", lambda e: self.click_select(e, True))
        self.tree.bind("<Command-ButtonPress-1>" if IS_MAC else "<Control-ButtonPress-1>",
                       lambda e: self.click_select(e, False))
        self.menu = tk.Menu(root, tearoff=False)
        self.menu.add_command(label="Redo from name", command=self.redo_selected)
        self.menu.add_command(label="Set date…", command=self.set_date_selected)
        self.menu.add_command(label="Don't change", command=self.exclude_selected)
        self.menu.add_command(label="Undo my choice", command=self.reset_selected)
        self.menu.add_separator()
        self.menu.add_command(label="Open photo", command=lambda: self.open_photo(None))

        df = ttk.LabelFrame(split, text="What will change in the selected photo", padding=(8, 4))
        split.add(df, weight=2)
        self.details = tk.Text(df, height=10, wrap="word", font="TkFixedFont", relief="flat",
                               background="#fafafa", padx=6, pady=4, cursor="arrow")
        dys = ttk.Scrollbar(df, orient="vertical", command=self.details.yview)
        self.details.configure(yscrollcommand=dys.set)
        dys.pack(side="right", fill="y")
        self.details.pack(fill="both", expand=True)
        self.details.tag_configure("head", font=("TkDefaultFont", BASE, "bold"))
        self.details.tag_configure("new", foreground="#1a5fb4")
        self.details.tag_configure("replace", foreground="#813d9c")
        self.details.tag_configure("kept", foreground="#77767b")
        self.details.tag_configure("warn", foreground="#c64600")
        self.details.tag_configure("text", font=("TkDefaultFont", BASE))

        # Status
        st = ttk.Frame(outer)
        st.pack(fill="x", pady=(8, 0))
        self.status = ttk.Label(st, text="")
        self.status.pack(side="left")
        self.bar = ttk.Progressbar(st, length=260, mode="determinate")
        self.bar.pack(side="right")

        root.protocol("WM_DELETE_WINDOW", self.close)
        if IS_MAC:  # ⌘Q / Quit menu should go through the same "unsaved changes?" check
            root.createcommand("tk::mac::Quit", self.close)
        self.change_view()
        self.refresh_buttons()
        if not self.exiftool:
            self.status.config(text="ExifTool is not installed - see message.")
            root.after(200, lambda: messagebox.showerror(
                APP_NAME, "ExifTool is needed to write photo metadata but isn't installed.\n\n"
                          f"{core.install_exiftool_hint()}, then reopen Photo Dater.", parent=root))
        else:
            self.status.config(text="Choose your photos folder, then click Preview.")
        root.after(100, self.poll)
        if self.check_updates.get():
            root.after(1500, self.check_for_update)

    # -- settings ------------------------------------------------------------
    def options(self) -> core.Options:
        month = MONTHS.index(self.month.get()) + 1
        day = int(self.day.get())
        core.dt.date(2001, month, day)  # raises ValueError for e.g. 31 February
        return core.Options(use_folder_names=self.use_folders.get(), default_month=month,
                            default_day=day, include_videos=self.videos.get(),
                            redo="mismatched" if self.fix_mismatched.get() else "none",
                            exclude=tuple(self.exclude))

    def settings_key(self):
        return (self.folder.get().strip(), self.use_folders.get(), self.videos.get(),
                self.month.get(), self.day.get(), self.fix_mismatched.get(), tuple(self.exclude))

    def show_exclude(self):
        root = Path(self.folder.get().strip()).expanduser() if self.folder.get().strip() else None
        shown = [core.describe_exclusion(e, root) for e in self.exclude]
        text = ", ".join(shown) if shown else "none"
        self.exclude_label.config(text=text if len(text) <= 70 else text[:67].rstrip(", ") + "…")

    def edit_exclude(self):
        if self.busy:
            return
        d = ExcludeDialog(self.root, self.exclude, self.folder.get().strip())
        self.root.wait_window(d)
        if d.result is not None and d.result != self.exclude:
            old = self.exclude
            preview_is_current = (self.rows and self.planned_with == self.settings_key() and not any(
                r["action"] in ("written", "redone", "FAILED") for r in self.rows))
            self.exclude = d.result
            self.save_settings()
            self.show_exclude()
            if preview_is_current:
                if set(old) <= set(self.exclude):
                    self.leave_out_from_preview()   # only more left out: just take those photos off the list
                else:
                    self.preview()                  # photos that were left out before need reading now
            self.refresh_buttons()

    def leave_out_from_preview(self):
        """Take the photos in newly left-out folders off the current preview (no need to scan again)."""
        root = Path(self.folder.get().strip()).expanduser()
        kept, folders = core.leave_out(self.rows, root, self.exclude)
        gone = len(self.rows) - len(kept)
        still_listed = {id(r) for r in kept}
        for r in self.rows:
            if id(r) not in still_listed:
                self.overrides.pop(r["file"], None)
        self.rows, self.planned_with = kept, self.settings_key()
        self.fill_table()
        if not self.rows:
            self.status.config(text="No photos left to check - they're all in left-out folders.")
        else:
            self.status.config(text="PREVIEW - nothing changed yet." + (
                f" Took {plural(gone, 'photo')} in {plural(len(folders), 'left-out folder')} off the list."
                if gone else ""))

    def counts(self) -> dict:
        return core.count(self.rows)

    # -- refreshing the window ---------------------------------------------------
    def refresh_buttons(self):
        c = self.counts()
        n = c["will write"] + c["will redo"]
        ready = not self.busy and self.planned_with == self.settings_key() and n > 0
        self.write_btn.config(state="normal" if ready else "disabled",
                              text=f"3.  Write changes to {plural(n, 'photo')}" if ready else "3.  Write changes")
        self.test_btn.config(state="normal" if ready else "disabled")
        self.preview_btn.config(state="disabled" if self.busy or not self.exiftool else "normal")
        self.report_btn.config(state="normal" if self.rows and not self.busy else "disabled")
        self.backups_btn.config(state="disabled" if self.busy else "normal")
        stale = self.rows and self.planned_with != self.settings_key()
        if stale and not self.busy:
            self.summary.config(text="Settings changed - click Preview again.")
        elif self.rows:
            self.set_summary()
        self.refresh_toolbar()

    def set_summary(self):
        c = self.counts()
        if c["written"] or c["redone"] or c["FAILED"]:
            parts = [f"{c['written']} dated" if c["written"] else "",
                     f"{c['redone']} re-dated" if c["redone"] else "",
                     f"{c['FAILED']} failed" if c["FAILED"] else ""]
        else:
            parts = [f"{c['will write']} will be dated",
                     f"{c['will redo']} will be re-dated" if c["will redo"] else "",
                     f"{c['already dated']} left as they are" if c["already dated"] else "",
                     f"{c['skipped']} can't be dated" if c["skipped"] else ""]
        self.summary.config(text="  ·  ".join(p for p in parts if p))

    def click_select(self, event, extend: bool):
        """A click sets where Shift/Ctrl+arrows carry on from. Shift-click selects from the last plain click
        (or arrow-key move) to here, the same way Shift+arrows do."""
        item = self.tree.identify_row(event.y)
        if not item:
            return None
        if not extend:
            self.sel_anchor = self.sel_cursor = item
            return None
        items = self.tree.get_children()
        anchor = self.sel_anchor if self.sel_anchor in items else (self.tree.focus() or item)
        if anchor not in items:
            anchor = item
        a, b = sorted((items.index(anchor), items.index(item)))
        self.sel_anchor, self.sel_cursor = anchor, item
        self.tree.selection_set(items[a:b + 1])
        self.tree.focus(item)
        self.tree.focus_set()
        return "break"

    def key_select(self, step, extend: bool):
        items = self.tree.get_children()
        if not items:
            return "break"
        cur = self.sel_cursor if self.sel_cursor in items else (self.tree.focus() or "")
        if cur not in items:
            cur = (self.tree.selection() or items[:1])[0]
        i = items.index(cur)
        if step in ("page", "-page"):
            row_h = int(ttk.Style(self.root).lookup("Treeview", "rowheight") or 24)
            page = max(1, self.tree.winfo_height() // row_h - 2)
            j = i + (page if step == "page" else -page)
        elif step == "home":
            j = 0
        elif step == "end":
            j = len(items) - 1
        else:
            j = i + step
        j = max(0, min(len(items) - 1, j))
        new = items[j]
        if extend:
            anchor = self.sel_anchor if self.sel_anchor in items else cur
            a, b = sorted((items.index(anchor), j))
            self.sel_anchor = anchor
            self.tree.selection_set(items[a:b + 1])
        else:
            self.sel_anchor = new
            self.tree.selection_set(new)
        self.sel_cursor = new
        self.tree.focus(new)
        self.tree.see(new)
        return "break"

    def selected(self) -> list[dict]:
        return [self.rows[int(i)] for i in self.tree.selection()]

    def refresh_toolbar(self):
        sel = self.selected()
        idle = not self.busy and self.planned_with == self.settings_key()
        writable = [r for r in sel if r["readable"] and r["action"] not in ("written", "redone")]
        self.sel_label.config(text=f"{len(sel)} selected" if sel else "Select photos to:")
        self.redo_btn.config(state="normal" if idle and any(
            r["_name_found"] and r["action"] in ("already dated", "excluded", "will redo") and r["existing"]
            for r in writable) else "disabled")
        self.setdate_btn.config(state="normal" if idle and writable else "disabled")
        self.exclude_btn.config(state="normal" if idle and any(
            r["action"] in ("will write", "will redo") for r in sel) else "disabled")
        self.reset_btn.config(state="normal" if idle and any(r["file"] in self.overrides for r in sel)
                              else "disabled")

    def row_values(self, r: dict):
        label = STATUS[r["action"]][0]
        if r["action"] == "already dated" and r["mismatch"]:
            label = "Has a date ≠ name"
        new = r["date"][:16] if r["action"] in CHANGING else ""
        note = r["note"]
        if r["action"] in ("will write", "written"):
            note = r["from"]
        elif r["action"] in ("will redo", "redone"):
            note = f"replaces current date · {r['from']}"
        elif r["action"] == "excluded":
            note = "you chose not to change it"
        return (r["rel"], label, core.nice_date(r["existing"]) if r["existing"] else "—", new, note)

    def update_counts(self):
        for name, b in self.filter_buttons.items():
            n = sum(1 for r in self.rows if FILTERS[name](r))
            b.config(text=f"{name} ({n})" if self.rows else name)
        mm = sum(1 for r in self.rows if r["existing"] and r["mismatch"] and r["action"] == "already dated")
        view = self.filter.get()
        self.hint_btn.pack_forget()
        if self.rows and view == "Already dated" and mm:
            self.hint_btn.config(text=f"Select the {mm} that don't match their name")
            self.hint_btn.pack(side="right")
        elif self.rows and view == "Date doesn't match name" and mm:
            self.hint_btn.config(text=f"Redo all {mm} from their names")
            self.hint_btn.pack(side="right")
        self.root.after_idle(self.wrap_hint)

    def wrap_hint(self):
        w = self.hint_frame.winfo_width()
        room = self.hint_btn.winfo_reqwidth() + 40 if self.hint_btn.winfo_ismapped() else 30
        self.hint.config(wraplength=max(300, w - room))

    def change_view(self):
        self.hint.config(text=HINTS[self.filter.get()])
        self.fill_table()

    def fill_table(self):
        self.tree.delete(*self.tree.get_children())
        want = FILTERS[self.filter.get()]
        first = None
        for i, r in enumerate(self.rows):
            if want(r):
                self.tree.insert("", "end", iid=str(i), tags=(r["action"],), values=self.row_values(r))
                first = first or str(i)
        self.update_counts()
        if first:
            self.tree.selection_set(first)
            self.tree.see(first)
        self.on_select()

    def update_rows(self, rows: list[dict]):
        """Redraw only the rows that changed (keeps selection and scroll position)."""
        index = {id(r): i for i, r in enumerate(self.rows)}
        for r in rows:
            iid = str(index[id(r)])
            if self.tree.exists(iid):
                self.tree.item(iid, values=self.row_values(r), tags=(r["action"],))
        self.update_counts()
        self.refresh_buttons()
        self.show_details()

    def on_select(self):
        self.refresh_toolbar()
        self.show_details()

    def set_details(self, parts):
        self.details.config(state="normal")
        self.details.delete("1.0", "end")
        for text, tag in parts:
            self.details.insert("end", text, tag)
        self.details.config(state="disabled")

    def show_details(self):
        sel = self.selected()
        if not sel:
            msg = ("Select a photo in the list to see exactly what will change in it.\n\n"
                   f"Tip: {CMD}-click or Shift-click to pick several photos, or hold Shift (or Ctrl) and use the "
                   "arrow keys, Page Up / Page Down, Home or End. Press Delete for “Don't change”, "
                   f"{'Control-click' if IS_MAC else 'right-click'} for more options." if self.rows else
                   "Choose a folder and click Preview. Nothing is changed until you click Write changes.")
            self.set_details([(msg, "text")])
            return
        if len(sel) > 1:
            c = core.count(sel)
            parts = [(f"{len(sel)} photos selected:\n", "head")]
            for action, n in c.items():
                if n and action in STATUS:
                    parts.append((f"  {STATUS[action][0]}: {n}\n", "text"))
            parts.append(("\nUse the buttons above the list to change what happens to them.", "kept"))
            self.set_details(parts)
            return
        r = sel[0]
        parts = [(r["rel"] + "\n", "head")]
        if r["existing"]:
            parts.append((f"Current date: {core.nice_date(r['existing'])}   ({r['existing_tag']})\n", "text"))
        a = r["action"]
        if a in CHANGING:
            if a == "FAILED":
                parts.append((f"Writing failed: {r['note']}\n", "warn"))
            elif a in ("written", "redone"):
                parts.append(("These changes were written:\n", "text"))
            else:
                parts.append((f"New date: {core.describe_date(r)}\n", "text"))
                if a == "will redo":
                    parts.append(("The current date will be replaced.\n", "replace"))
            parts.append(("\n", ""))
            changes = core.describe_changes(r, self.file_time.get(), self.backup.get())
            for line, c in zip(core.format_changes(changes), changes):
                tag = "kept" if c.new is None else "replace" if c.old and c.tag else "new"
                parts.append(("  " + line + "\n", tag))
            if a == "will redo" and not self.backup.get():
                parts.append(("\n  Backups are off - the current date can't be restored afterwards.", "warn"))
        elif a == "already dated":
            nf = r["_name_found"]
            if nf and r["mismatch"]:
                parts.append((f"The name suggests {r['note'].replace('name says ', '')} - that's different.\n\n",
                               "warn"))
            elif nf:
                parts.append(("The date matches the name.\n\n", "text"))
            parts.append(("This photo will be left alone. To replace its date, click "
                          + ("“Redo from name” or " if nf else "") + "“Set date…”.", "kept"))
        elif a == "excluded":
            parts.append(("You chose not to change this photo. Click “Undo my choice” to put it back.", "kept"))
        else:
            parts.append((f"Not changed - {r['note']}.\n\n", "warn"))
            if r["readable"]:
                parts.append(("To give it a date yourself, click “Set date…”.", "kept"))
        self.set_details(parts)

    # -- the user's choices for selected photos ----------------------------------
    def apply_choice(self, r: dict, choice: tuple) -> bool:
        """Apply 'redo' / 'date' / 'exclude' to a row. Returns False if it doesn't apply."""
        kind = choice[0]
        if kind == "redo":
            if not (r["existing"] and r["_name_found"]):
                return False
            r["action"] = "will redo"
            core.set_new_date(r, r["_name_found"], r["_name_from"])
        elif kind == "date":
            if not r["readable"]:
                return False
            f: core.Found = choice[1]
            r["action"] = "will redo" if r["existing"] else "will write"
            core.set_new_date(r, core.Found(f.when, f.precision, f.source), "typed in")
        elif kind == "exclude":
            if r["action"] not in ("will write", "will redo"):
                return False
            r["action"] = "excluded"
        return True

    def reset_row(self, r: dict):
        auto = r["_auto"]
        r["action"], r["note"] = auto["action"], auto["note"]
        core.set_new_date(r, auto["found"], auto["from"])

    def choose_for_selected(self, choice: tuple) -> tuple[int, int]:
        changed, skipped = [], 0
        for r in self.selected():
            if r["action"] in ("written", "redone"):
                skipped += 1
                continue
            if self.apply_choice(r, choice):
                self.overrides[r["file"]] = choice
                changed.append(r)
            else:
                skipped += 1
        self.update_rows(changed)
        return len(changed), skipped

    def redo_selected(self):
        n, skipped = self.choose_for_selected(("redo",))
        msg = f"{plural(n, 'photo')} will be re-dated from {'its' if n == 1 else 'their'} name."
        if skipped:
            msg += f" {plural(skipped, 'other photo')} skipped (no date in the name or no date to redo) " \
                   "- use “Set date…” for those."
        self.status.config(text=msg + " Nothing is written until you click Write changes.")

    def set_date_selected(self):
        sel = [r for r in self.selected() if r["readable"]]
        if not sel:
            return
        guess = (sel[0]["_name_found"].when.year if sel[0]["_name_found"] else
                 core._date_parts(sel[0]["existing"])[0] if sel[0]["existing"] else 2000)
        dlg = SetDateDialog(self.root, len(sel), guess, self.options())
        self.root.wait_window(dlg)
        if dlg.result:
            n, _ = self.choose_for_selected(("date", dlg.result))
            self.status.config(text=f"{plural(n, 'photo')} will get the date you typed. "
                                    "Nothing is written until you click Write changes.")

    def exclude_selected(self):
        n, _ = self.choose_for_selected(("exclude",))
        if n:
            self.status.config(text=f"{plural(n, 'photo')} won't be changed.")

    def reset_selected(self):
        changed = []
        for r in self.selected():
            if r["file"] in self.overrides and r["action"] not in ("written", "redone"):
                del self.overrides[r["file"]]
                self.reset_row(r)
                changed.append(r)
        self.update_rows(changed)
        self.status.config(text=f"{plural(len(changed), 'photo')} put back to what Photo Dater suggested.")

    def hint_action(self):
        mism = [str(i) for i, r in enumerate(self.rows)
                if r["existing"] and r["mismatch"] and r["action"] == "already dated" and self.tree.exists(str(i))]
        self.tree.selection_set(mism)
        if mism:
            self.tree.see(mism[0])
        if self.filter.get() == "Date doesn't match name":
            self.redo_selected()

    def context_menu(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and iid not in self.tree.selection():
            self.tree.selection_set(iid)
        self.refresh_toolbar()
        for i, b in enumerate((self.redo_btn, self.setdate_btn, self.exclude_btn, self.reset_btn)):
            self.menu.entryconfig(i, state=str(b.cget("state")))
        self.menu.tk_popup(event.x_root, event.y_root)

    def open_photo(self, event):
        item = self.tree.identify_row(event.y) if event else (self.tree.selection() or [None])[0]
        if item:   # Preview on macOS, the default viewer on Linux and Windows
            open_in_file_manager(Path(self.rows[int(item)]["file"]))

    def choose(self):
        path = ask_folder(self.root, self.folder.get())
        if path:
            self.folder.set(path)

    def set_busy(self, busy: bool):
        self.busy = busy
        self.root.config(cursor="watch" if busy else "")
        self.refresh_buttons()

    # -- preview / write -----------------------------------------------------------
    def preview(self):
        if self.busy or not self.exiftool:
            return
        folder = Path(self.folder.get().strip()).expanduser()
        if not self.folder.get().strip() or not folder.exists():
            messagebox.showwarning(APP_NAME, "Please choose a folder that exists.", parent=self.root)
            return
        try:
            opts = self.options()
        except ValueError:
            messagebox.showwarning(APP_NAME, "That day doesn't exist in the chosen month.", parent=self.root)
            return
        if str(folder) != self.overrides_folder:
            self.overrides, self.overrides_folder = {}, str(folder)
        key = self.settings_key()
        self.rows = []
        self.fill_table()
        self.summary.config(text="")
        self.set_busy(True)

        def work():
            try:
                skipped: list = []
                rows, _ = core.plan(folder, opts, self.exiftool, skipped_folders=skipped,
                                    progress=lambda st, d, t: self.events.put(("progress", st, d, t)))
                self.events.put(("planned", rows, key, len(skipped)))
            except Exception as e:  # noqa: BLE001 - show any failure to the user
                self.events.put(("error", f"Couldn't scan the folder:\n\n{e}"))
        threading.Thread(target=work, daemon=True).start()

    def write(self):
        c = self.counts()
        n_new, n_redo = c["will write"], c["will redo"]
        if self.busy or not (n_new or n_redo) or self.planned_with != self.settings_key():
            return
        lines = []
        if n_new:
            lines.append(f"•  Add a date to {plural(n_new, 'photo')} that don't have one")
        if n_redo:
            lines.append(f"•  REPLACE the existing date in {plural(n_redo, 'photo')}")
        msg = "Write these changes?\n\n" + "\n".join(lines) + "\n\n"
        if self.backup.get():
            msg += "A backup of each original is kept, so you can undo this later (Backups ▾ menu)."
            ok = messagebox.askokcancel(APP_NAME, msg, parent=self.root)
        else:
            msg += "Backups are OFF - you won't be able to undo this. Continue anyway?"
            ok = messagebox.askyesno(APP_NAME, msg, icon="warning", default="no", parent=self.root)
        if not ok:
            return
        jobs = core.jobs_from_rows(self.rows, self.file_time.get())
        self.write_started = core.dt.datetime.now()
        backup = self.backup.get()
        local = self.local_copies.get()
        self.set_busy(True)

        def work():
            try:
                ok_n, errors = core.write_dates(
                    jobs, self.exiftool, backup=backup, local_copies=local,
                    progress=lambda d, t: self.events.put(("progress", "Writing ...", d, t)))
                core.mark_results(self.rows, errors)
                self.events.put(("progress", "Checking the photos that were written ...", 0, 0))
                core.verify_written(self.rows, self.exiftool)
                self.events.put(("written", ok_n, errors))
            except Exception as e:  # noqa: BLE001
                self.events.put(("error", f"Writing stopped with an error:\n\n{e}"))
        threading.Thread(target=work, daemon=True).start()

    def test_copies(self):
        c = self.counts()
        if self.busy or not (c["will write"] or c["will redo"]) or self.planned_with != self.settings_key():
            return
        samples = core.pick_samples(self.rows)
        types: dict[str, int] = {}
        for r in samples:
            types[core.file_type(r)] = types.get(core.file_type(r), 0) + 1
        test_dir = core.default_test_folder()
        msg = ("Try the changes on copies first?\n\n"
               f"Photo Dater will copy {plural(len(samples), 'photo')} - one of each type ("
               + ", ".join(f"{t}" for t in types) + ")"
               + (", plus one per type whose existing date will be replaced" if c["will redo"] else "")
               + f" - into a new test folder:\n\n{test_dir}\n\n"
               "and write the new dates into the copies only. Then it checks the copies.\n\n"
               "Your original photos are not changed.")
        if not messagebox.askokcancel(APP_NAME, msg, parent=self.root):
            return
        file_time = self.file_time.get()
        self.set_busy(True)

        def work():
            try:
                results = core.test_on_copies(
                    self.rows, test_dir, self.exiftool, file_time,
                    progress=lambda st, d, t: self.events.put(("progress", st, d, t)))
                self.events.put(("tested", results, test_dir))
            except Exception as e:  # noqa: BLE001
                self.events.put(("error", f"The test couldn't be completed:\n\n{e}\n\nYour photos were not changed."))
        threading.Thread(target=work, daemon=True).start()

    def save_report(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".csv",
                                            initialfile="photo_dater_report.csv",
                                            filetypes=[("CSV spreadsheet", "*.csv")])
        if path:
            core.write_report(self.rows, Path(path), self.file_time.get(), self.backup.get())
            self.status.config(text=f"Report saved to {path}")

    # -- backups -----------------------------------------------------------------
    def _backup_folder(self) -> Path | None:
        folder = Path(self.folder.get().strip()).expanduser()
        if not self.folder.get().strip() or not folder.is_dir():
            messagebox.showwarning(APP_NAME, "Please choose your photos folder first.", parent=self.root)
            return None
        return folder

    def restore_backups(self):
        folder = self._backup_folder()
        if not folder:
            return
        backups = find_backups(folder)
        if not backups:
            messagebox.showinfo(APP_NAME, "There are no backups in this folder, so there's nothing to undo.",
                                parent=self.root)
            return
        if not messagebox.askokcancel(
                APP_NAME, f"Put back the original version of {plural(len(backups), 'photo')}?\n\n"
                          "Every photo in this folder that has a backup (photo.jpg_original) goes back to how "
                          "it was before it was changed, and the backups are removed.", parent=self.root):
            return
        self._run_backup_cmd(["-restore_original"], folder, f"Put back {plural(len(backups), 'original')}.")

    def delete_backups(self):
        folder = self._backup_folder()
        if not folder:
            return
        backups = find_backups(folder)
        if not backups:
            messagebox.showinfo(APP_NAME, "There are no backups in this folder.", parent=self.root)
            return
        if not messagebox.askyesno(
                APP_NAME, f"Delete {plural(len(backups), 'backup')}?\n\nYour photos keep their new dates, "
                          "but you won't be able to undo the changes any more.",
                icon="warning", default="no", parent=self.root):
            return
        self._run_backup_cmd(["-delete_original!"], folder, f"Deleted {plural(len(backups), 'backup')}.")

    def _run_backup_cmd(self, args, folder: Path, done_msg: str):
        self.set_busy(True)
        self.status.config(text="Working ...")
        self.bar.config(mode="indeterminate")
        self.bar.start(15)

        def work():
            r = core.run_exiftool(self.exiftool, ["-q", "-q", *args, "-r", str(folder)])
            self.events.put(("backups", r.returncode, done_msg, (r.stderr or "").strip()))
        threading.Thread(target=work, daemon=True).start()

    # -- background thread -> window -------------------------------------------------
    def poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "progress":
                    _, stage, done, total = ev
                    if total:
                        self.bar.stop()
                        self.bar.config(mode="determinate", maximum=total, value=done)
                        self.status.config(text=f"{stage} {done} of {total}")
                    else:
                        self.bar.config(mode="indeterminate")
                        self.bar.start(15)
                        self.status.config(text=stage)
                elif kind == "planned":
                    _, rows, key, n_left_out = ev
                    for r in rows:
                        r["_auto"] = {"action": r["action"], "note": r["note"],
                                      "found": r["_found"], "from": r["from"]}
                        if r["file"] in self.overrides:
                            if not self.apply_choice(r, self.overrides[r["file"]]):
                                del self.overrides[r["file"]]
                    self.rows, self.planned_with = rows, key
                    self.bar.stop()
                    self.bar.config(mode="determinate", maximum=100, value=100)
                    self.set_busy(False)
                    self.fill_table()
                    c = self.counts()
                    left_out = (f" ({plural(n_left_out, 'folder')} left out.)" if n_left_out else "")
                    if not self.rows:
                        self.status.config(text="No photos found in that folder." + left_out)
                    else:
                        self.status.config(text="PREVIEW - nothing changed yet." + left_out + " Tip: “Test on "
                                                "copies” tries one photo of each type first, without touching "
                                                "your photos.")
                    if self.rows and not c["will write"] and not c["skipped"] and c["already dated"]:
                        self.filter.set("Already dated")
                        self.change_view()
                elif kind == "written":
                    _, ok, errors = ev   # rows were already marked and checked in the worker thread
                    for r in self.rows:  # written photos are done; forget the choices made for them
                        if r["action"] in ("written", "redone"):
                            self.overrides.pop(r["file"], None)
                    self.bar.config(mode="determinate", maximum=100, value=100)
                    self.set_busy(False)
                    self.filter.set("Will change")
                    self.change_view()
                    fc = self.counts()
                    self.status.config(text=f"Done - {plural(fc['verified'], 'photo')} written and checked" +
                                            (f", {fc['FAILED']} failed (see list)." if fc["FAILED"] else "."))
                    report = None
                    try:
                        report, _csv = core.save_run_report(
                            self.rows, Path(self.folder.get().strip()).expanduser(), self.write_started,
                            core.dt.datetime.now(), self.backup.get(), self.file_time.get(), {
                                "Use folder names": "yes" if self.use_folders.get() else "no",
                                "Year-only date": f"{self.day.get()} {self.month.get()}",
                                "Redo existing dates": core.REDO_LABELS["chosen"] if any(
                                    r["action"] == "redone" for r in self.rows) else "no",
                                "Folders left out": ", ".join(self.exclude) or "none",
                                "Worked on local copies": "yes" if self.local_copies.get() else "no"})
                    except OSError as e:
                        self.status.config(text=f"Done, but the report couldn't be saved: {e}")
                    FinishedDialog(self.root, self.counts(), report)
                elif kind == "tested":
                    _, results, test_dir = ev
                    self.bar.stop()
                    self.bar.config(mode="determinate", maximum=100, value=100)
                    self.set_busy(False)
                    good = all(r["ok"] for r in results)
                    self.status.config(text=("Test passed - all copies came out as previewed. " if good else
                                             "Test found problems - see the results. ")
                                       + "Your original photos have not been changed.")
                    TestResultsDialog(self.root, results, test_dir)
                elif kind == "backups":
                    _, rc, done_msg, err = ev
                    self.bar.stop()
                    self.bar.config(mode="determinate", maximum=100, value=100)
                    self.set_busy(False)
                    if rc == 0:
                        self.status.config(text=done_msg)
                        messagebox.showinfo(APP_NAME, done_msg, parent=self.root)
                        if self.rows:
                            self.preview()  # show the folder as it is now
                    else:
                        messagebox.showerror(APP_NAME, f"That didn't fully work:\n\n{err[:500]}", parent=self.root)
                elif kind == "update-found":
                    self.update_info = ev[1]
                    u = ev[1]
                    self.show_banner(f"Photo Dater {u.version} is available - you have {core.__version__}.",
                                     update_label="Update now" if updater.can_install() else "Download")
                elif kind == "update-progress":
                    _, done, total = ev
                    pct = f" {done * 100 // total}%" if total else ""
                    self.show_banner(f"Downloading Photo Dater {self.update_info.version}...{pct}", buttons=False)
                elif kind == "update-status":
                    self.show_banner(ev[1], buttons=False)
                elif kind == "update-installed":
                    self.set_busy(False)
                    self.show_banner(f"Photo Dater {self.update_info.version} is installed.",
                                     update_label="Restart now", update_cmd=self.restart_app)
                elif kind == "update-mac-ready":
                    _, staged, target = ev
                    self.show_banner(f"Restarting into Photo Dater {self.update_info.version}...", buttons=False)
                    updater.swap_mac(staged, target, os.getpid())
                    self.close(force=True)
                    return
                elif kind == "update-windows-ready":
                    self.show_banner(f"Restarting into Photo Dater {self.update_info.version}...", buttons=False)
                    updater.run_windows_installer(ev[1], os.getpid())
                    self.close(force=True)
                    return
                elif kind == "update-failed":
                    self.set_busy(False)
                    self.show_banner(f"The update didn't work: {ev[1]}", update_label="Download it yourself",
                                     update_cmd=self.open_release_page)
                elif kind == "error":
                    self.bar.stop()
                    self.set_busy(False)
                    self.status.config(text="Stopped.")
                    messagebox.showerror(APP_NAME, ev[1], parent=self.root)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    # -- updates --------------------------------------------------------------------
    def check_for_update(self):
        def work():
            try:
                u = updater.check(core.__version__)
            except Exception:  # noqa: BLE001 - offline, rate-limited...: say nothing
                return
            if u:
                self.events.put(("update-found", u))
        threading.Thread(target=work, daemon=True).start()

    def show_banner(self, text, buttons=True, update_label="Update now", update_cmd=None):
        self.banner_text.config(text=text)
        for w in (self.banner_update, self.banner_notes, self.banner_close):
            w.pack_forget()
        if buttons:
            self.banner_close.pack(side="right", padx=(8, 0))
            self.banner_update.config(text=update_label, command=update_cmd or self.start_update)
            self.banner_update.pack(side="right", padx=(8, 0))
            if update_cmd is None:
                self.banner_notes.pack(side="right")
        if not self.banner.winfo_ismapped():
            self.banner.pack(fill="x", before=self.outer)

    def hide_banner(self):
        self.banner.pack_forget()

    def open_release_page(self):
        if self.update_info and self.update_info.page_url:
            open_in_file_manager(self.update_info.page_url)

    def start_update(self):
        u = self.update_info
        if not u:
            return
        if not updater.can_install():
            self.open_release_page()
            return
        if self.busy:
            messagebox.showinfo(APP_NAME, "Photo Dater is busy. Update when it has finished.", parent=self.root)
            return
        msg = f"Download and install Photo Dater {u.version}?\n\n"
        msg += ("You'll be asked for your password to install it." if updater.how_installed() == "deb" else
                "Photo Dater will close, update itself and open again.")
        if any(r["action"] in ("will write", "will redo") for r in self.rows):
            msg += "\n\nChanges you haven't written yet will be lost."
        if not messagebox.askokcancel(APP_NAME, msg, parent=self.root):
            return
        self.set_busy(True)

        def work():
            try:
                path = updater.download(u, lambda d, t: self.events.put(("update-progress", d, t)))
                if updater.how_installed() == "deb":
                    self.events.put(("update-status", f"Installing Photo Dater {u.version}..."))
                    updater.install_deb(path)
                    self.events.put(("update-installed",))
                elif updater.how_installed() == "windows-app":
                    self.events.put(("update-windows-ready", path))
                else:
                    target = updater.current_app_bundle()
                    if not target:
                        raise RuntimeError("couldn't find where Photo Dater is installed")
                    self.events.put(("update-mac-ready", updater.prepare_mac(path, target), target))
            except Exception as e:  # noqa: BLE001
                self.events.put(("update-failed", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def restart_app(self):
        subprocess.Popen(updater.restart_command(), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close(force=True)

    def save_settings(self):
        save_settings({"folder": self.folder.get().strip(), "use_folders": self.use_folders.get(),
                       "backup": self.backup.get(), "file_time": self.file_time.get(),
                       "videos": self.videos.get(), "month": self.month.get(), "day": self.day.get(),
                       "fix_mismatched": self.fix_mismatched.get(), "check_updates": self.check_updates.get(),
                       "local_copies": self.local_copies.get(), "exclude": self.exclude,
                       "geometry": self.root.geometry()})

    def close(self, force: bool = False):
        if force:
            self.save_settings()
            self.root.destroy()
            return
        if self.busy and not messagebox.askokcancel(
                APP_NAME, "Photo Dater is still working. Quit anyway?\n\n"
                          "(Photos already written keep their dates; the rest are left unchanged.)",
                parent=self.root):
            return
        pending = sum(1 for r in self.rows if r["action"] in ("will write", "will redo"))
        if pending and not self.busy and self.overrides and not messagebox.askokcancel(
                APP_NAME, f"You haven't written your changes yet ({plural(pending, 'photo')}).\n\n"
                          "Quit without writing them?", parent=self.root):
            return
        self.save_settings()
        self.root.destroy()


def run(folder: str | None = None) -> int:
    root = tk.Tk(className="photo-dater")
    # Give the window manager several sizes so the title bar / taskbar / Alt-Tab icons are crisp.
    here = Path(__file__).parent
    images = []
    for size in (16, 32, 48, 64, 128, 256):
        for base in (Path("/usr/share/icons/hicolor"), here / "icons" / "hicolor"):
            p = base / f"{size}x{size}" / "apps" / "photo-dater.png"
            if p.exists():
                try:
                    images.append(tk.PhotoImage(file=str(p)))
                except tk.TclError:
                    pass
                break
    if not images and (here / "photo-dater.png").exists():
        images.append(tk.PhotoImage(file=str(here / "photo-dater.png")))
    if images:
        root.iconphoto(True, *images)
        root._icon_images = images  # keep references alive
    app = App(root)
    if folder:  # photo-dater --gui /path : open on that folder and preview straight away
        app.folder.set(str(Path(folder).expanduser().resolve()))
        root.after(300, app.preview)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
