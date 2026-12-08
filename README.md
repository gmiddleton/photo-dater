# Photo Dater

A Linux, Mac and Windows app that adds the "date taken" to photos, using the year or date in their filenames.
Photos that already have a date are left alone, unless you choose to redo them.

![](photo-dater.png)

## Install (Debian, Ubuntu, Mint and other Debian-based systems)

### With apt-get (recommended)

Photo Dater has its own apt repository, so you can install it with `apt-get` and `sudo apt upgrade` keeps it
up to date along with everything else. Add the repository once (its signing key, then where it is):

```bash
sudo curl -fsSLo /etc/apt/keyrings/photo-dater.gpg --create-dirs https://github.com/gmiddleton/photo-dater/releases/latest/download/photo-dater.gpg
```

```bash
sudo curl -fsSLo /etc/apt/sources.list.d/photo-dater.sources https://github.com/gmiddleton/photo-dater/releases/latest/download/photo-dater.sources
```

Then install it:

```bash
sudo apt-get update && sudo apt-get install photo-dater
```

apt also installs what the app needs (ExifTool, Python Tkinter and the zenity folder picker). Afterwards
**Photo Dater** is in your applications menu, and the `photo-dater` command works in a terminal
(`man photo-dater` for help).

The repository is the latest release on GitHub: each release carries the package index next to the `.deb`,
signed with the repository's key, and apt checks that signature before installing anything.

### From the .deb file

There are two ways to get the `.deb` package. Install it the same way afterwards. Installing the `.deb`
also adds the apt repository above (from version 1.11.0), so `sudo apt upgrade` keeps it up to date from then on.

**Option A: download it.** Get `photo-dater_<version>_all.deb` from the repository's **Releases** page,
then skip to step 2 below, running it in the folder you downloaded the file to.

**Option B: build it from this repository.** Do step 1 first, because the `.deb` doesn't exist until
you build it.

1. Build the package. In the repository folder, run:

   ```bash
   ./build-deb.sh
   ```

   This creates `photo-dater_<version>_all.deb` in the same folder. It needs nothing extra:
   `dpkg-deb` comes with every Debian-based system.

2. Install it:

   ```bash
   sudo apt install ./photo-dater_*_all.deb
   ```

   This picks up whichever version is in the folder. If there's more than one, type the full filename
   instead, for example `./photo-dater_1.4.0_all.deb`.

Use `apt` rather than `dpkg -i`: apt automatically installs what the app needs (ExifTool, Python Tkinter
and the zenity folder picker). Afterwards **Photo Dater** is in your applications menu, and the
`photo-dater` command works in a terminal (`man photo-dater` for help).

To remove it, run `sudo apt remove photo-dater`. Your photos aren't touched. The apt repository stays set
up, so you can reinstall it with `sudo apt-get install photo-dater`; to remove the repository as well, use
`sudo apt purge photo-dater`.

### Rebuilding the package

If you change the code, run `./build-deb.sh` again and then step 2 above to install the new version over
the old one. The script takes the version number from `__version__` in `photo_dater.py`, so raise
that number when you make changes. To see exactly which build is installed, run `photo-dater --version`
(or look at the window title): it shows the version and the git commit it was built from, e.g.
`1.4.1 (build 78a8bfa)`.

## Install on a Mac

1. Download `PhotoDater-<version>-mac.dmg` from the repository's **Releases** page (or from the latest
   **Actions** run). It works on both Apple Silicon and Intel Macs running macOS 11 or later.
2. Open the `.dmg` and drag **Photo Dater** onto **Applications**.
3. **The first time only:** macOS blocks apps that aren't from the App Store or a paid Apple developer
   account, so it will say Photo Dater "can't be opened" or "Apple could not verify" it.
   - Click **Done** (not "Move to Bin").
   - Open **System Settings → Privacy & Security**, scroll down to *"Photo Dater was blocked…"* and click
     **Open Anyway**, then confirm with your password.
   - On macOS 14 and earlier you can instead **Control-click** the app in Applications, choose **Open**,
     then **Open** again.

   After that it opens normally.

Everything is included. ExifTool is built into the app, so you don't need Homebrew or Python.

**Your NAS on a Mac:** in Finder choose **Go → Connect to Server…** (⌘K) and enter `smb://nas-name/photos`.
The share then appears under `/Volumes`, and in Photo Dater's **Choose…** dialog under *Locations*.

**Using it from Terminal (optional):** the app has the command line built in:

```bash
"/Applications/Photo Dater.app/Contents/MacOS/Photo Dater" ~/Pictures/old-scans --details
```

### Building the Mac app yourself

On a Mac with Python from python.org, run `mac/build-mac.sh`. It writes `mac/dist/Photo Dater.app` and a
`.dmg`. You normally don't need to: GitHub builds it automatically (see below).

## Install on Windows

1. Download `PhotoDater-<version>-windows-setup.exe` from the repository's **Releases** page (or from the
   latest **Actions** run). It works on 64-bit Windows 10 and 11.
2. Run it. It installs Photo Dater for you only (in `%LOCALAPPDATA%\Programs\Photo Dater`), so it doesn't ask
   for an administrator password, and adds **Photo Dater** to the Start menu.
3. **The first time only:** Windows may say it "protected your PC", because the setup program isn't signed
   by a known publisher. Click **More info**, then **Run anyway**.

Everything is included. ExifTool is built into the app, so you don't need to install it or Python.
To remove Photo Dater, use **Settings → Apps → Installed apps**. Your photos aren't touched.

**Your NAS on Windows:** open the share in File Explorer first (type `\\nas-name\photos` in the address bar),
or map it to a drive letter. It then shows up in Photo Dater's **Choose…** dialog under *Network* or
*This PC*.

**Using it from a terminal (optional):** `photo-dater.exe`, next to the app, is the command line:

```powershell
& "$env:LOCALAPPDATA\Programs\Photo Dater\photo-dater.exe" "D:\Old scans" --details
```

### Building the Windows app yourself

On Windows, with Python from python.org, [Inno Setup 6](https://jrsoftware.org/isinfo.php) and Git Bash,
run `windows/build-windows.sh`. It writes the app to `windows/dist/Photo Dater/` and the setup program to
`windows/dist/`. You normally don't need to: GitHub builds it automatically (see below).

## Using the app

1. Open **Photo Dater** from your applications menu, or run `photo-dater --gui /path/to/photos` to open it
   on a folder straight away.
2. Click **Choose…** and pick your photos folder. It searches all the folders inside it too.
3. Click **Preview**. This is preview mode: nothing is changed yet.
   - The list opens on **No date yet**: the photos without a date. Photos that already have one are
     under **Already dated** (see below if you want to redo any).
   - **Will be dated** (blue) shows the date it found and where it found it.
   - **Can't be dated** (orange) gives the reason, for example no year in the name.
   - **Click a photo** to see exactly what will change in it, in the panel below the list. Each tag shows
     its current value and its new value. Tags that are already set, such as an edit date, show as kept.
     The panel also lists the file-time change and the backup, if those options are on.
   - **Double-click** a photo to open it.
   - **Selecting several photos:** Shift-click, or Ctrl-click (⌘-click on a Mac) to add one at a time.
     With the keyboard, hold **Shift** (or **Ctrl**) and use the **arrow keys**, **Page Up / Page Down**,
     **Home** or **End** to extend the selection. **Delete** marks the selected photos **Don't change**.
4. **Optional but recommended: click Test on copies.** Photo Dater copies **one photo of each file type**
   (for example one JPEG, one PNG and one HEIC) into a new test folder in your Pictures folder. If you're
   replacing existing dates, it also copies one of those per type. It then writes the new dates into
   **the copies only**, and reads them back to check every tag came out exactly as previewed.
   - Your original photos are not touched.
   - The results say ✓ or ✗ for each file type. A ✗ tells you which kind of file has a problem before
     you run thousands of them.
   - Click **Open test folder** to look at the copies in your photo app. You can delete the test folder
     afterwards.
5. When you're happy, click **Write changes to N photos** and confirm.
6. When it's finished, a **Finished** window shows how many photos were dated, re-dated, failed, couldn't
   be dated, or were left alone. A **full report is saved automatically** in `Documents/Photo Dater reports`.
   Click **Open report** to see it in your web browser.
   - The report lists every photo with its date before and after, and where the new date came from.
   - Problems are listed first, in plain English (for example "the folder is read-only").
   - It also says how long the run took and how to undo it.
   - A spreadsheet (CSV) copy is saved next to it.

**Save report…** saves the full list, with every change, as a spreadsheet (CSV).

### Leaving folders out

To skip whole folders, click **Change…** next to **Leave out folders** in the options. Photos in those
folders, and in every folder inside them, aren't checked or changed.

- **Add folder…** picks one folder from your photos folder, for example `Holidays/2019 edits`.
- **Folder name** leaves out *every* folder with that name, wherever it is, for example `Screenshots`.
  Case doesn't matter, and `*` matches anything: `*edits*` skips every folder whose name contains "edits".

Click **Preview** again afterwards. The status line says how many folders were left out, and the report
lists them. The list is remembered for next time. Hidden folders and NAS system folders (`@eaDir`,
`#recycle`) are always skipped.

### Updates

When Photo Dater opens, it checks GitHub for a newer release. If there is one, a blue banner appears at the
top of the window: **"Photo Dater X is available"**, with **What's new** and **Update now**.

- **Update now** downloads the installer for your computer and checks its fingerprint (SHA-256) against
  the one GitHub publishes. Then it installs it:
  - **Linux:** the system asks for your password, then the new `.deb` is installed. Click **Restart now**
    to use it.
  - **Windows:** Photo Dater closes, the new setup program installs over the old version without asking
    anything, and Photo Dater opens again.
  - **Mac:** Photo Dater closes, replaces itself with the new version where it's installed (e.g.
    Applications), and opens again.
- The check is a single request to GitHub. Nothing about your photos is sent. If you're offline, nothing
  happens.
- **Turning it off:** untick **Check for new versions when Photo Dater opens** in the options.
- **When it can't update itself,** for example when running from a copy of the code rather than the
  installed app, the button opens the release page so you can download it yourself.

Updates arrive from version 1.7.0 onwards. Install 1.7.0 by hand once, and the banner takes care of
later versions.

### Redoing photos that already have a date

Photos that already have a date are never changed unless you choose to. In the preview:

- Click **Already dated** to see them. Each row shows its **current date** next to the date its name
  suggests, and the ones that don't match are marked **Has a date ≠ name**. A typical example is an
  old photo that was scanned in 2015, so it carries the scan date.
- **Select the ones that don't match their name** picks all the mismatched photos in one click.
  The **Date doesn't match name** view shows only those.
- With photos selected, use the buttons above the list (or right-click):
  - **↻ Redo from name** replaces the photo's date with the one from its filename.
  - **✎ Set date…** lets you type a year (plus the month and day if you know them). This works for any
    photo, including ones Photo Dater couldn't date, like `IMG_1998.jpg`.
  - **⊘ Don't change** leaves a photo alone.
  - **↺ Undo my choice** puts a photo back to what Photo Dater suggested.
- Click a photo to see **current value → new value** for every date tag. Replaced values are shown in purple.
  When a date is replaced, every date tag the photo has (EXIF, XMP, IPTC, PNG) is updated, so no app
  keeps showing the old date.
- **Write changes** asks you to confirm, and says how many dates will be added and how many replaced.

Changed your mind? The **Backups ▾** menu has **Undo all changes in this folder**, which puts the originals
back. Once you're happy, **Delete backups** tidies up the `_original` files.

### Getting to your NAS

The app needs your NAS share to be reachable as a folder:

- **Easiest:** open the NAS share in your file manager first (for example, Files → Other Locations →
  `smb://nas-name/photos`). It then shows up in the **Choose…** picker under network locations.
- **Faster for big libraries:** mount the share permanently (for example, at `/mnt/nas`) and pick that folder.

You need write permission on the share.

**Work on local copies (faster on a NAS).** Writing dates means ExifTool reads and rewrites each file in
many small steps, which is slow over a network. With **Work on local copies** ticked (off by default;
`--local-copies` on the command line), Photo Dater instead:

1. copies the photos to this computer, into a work folder in the temp folder (`/tmp` on Linux), in batches of up to 50 photos or
   2 GB, so a big library never fills your disk,
2. writes the dates into those copies,
3. uploads each finished copy next to its original and swaps it into place in one step, so a photo on the
   NAS is never half-written or missing, even if the run is interrupted,
4. deletes the work folder.

Backups (`photo.jpg_original`), undo and the check after writing work exactly as usual. Each report notes
whether local copies were used and how long the run took, so you can compare the two modes on your NAS.

## What it understands

| Filename                     | Date written            |
|------------------------------|-------------------------|
| `1998 Christmas.jpg`         | 1998-01-01 12:00        |
| `1880s c Smith ancestor tintype.jpg` | 1880-01-01 12:00 (a decade: "1880s" means the 1880s) |
| `1885-06-12 wedding.jpg`     | 1885-06-12 12:00        |
| `2004-07 Cornwall.jpg`       | 2004-07-01 12:00        |
| `1969 09 Brighton beach.jpg`   | 1969-09-01 12:00        |
| `2011.08.03 beach.jpg`       | 2011-08-03 12:00        |
| `IMG_20150612_143201.jpg`    | 2015-06-12 14:32:01     |
| `Photos/1987/party.jpg`      | 1987-01-01 12:00 (from the folder name; you can turn this off) |
| `IMG_1998.jpg`               | skipped (camera file number, not a year) |
| `Holiday 1999-2001.jpg`      | skipped (two different years) |

Years from 1826 (the oldest surviving photograph) up to today are recognised, so old family photos and
scans work. A year in the filename always wins over a year in a folder name.

When only the year is known, it uses 1 January by default; you can change this in the options.
The time is set to noon, so a time-zone shift can't move a photo into a different year.

## Photos that already have a date

If a photo already has a **date taken** that agrees with its filename, it isn't touched. These tags count as
a date taken:

- EXIF `DateTimeOriginal`
- XMP `DateTimeOriginal`, `DateCreated`
- IPTC `DateCreated`
- PNG `CreationTime`
- QuickTime `CreateDate` (the recording date of a video)

EXIF and XMP `CreateDate` don't count as a date taken: they're when the *file* was created or digitised.
Photoshop Elements, Lightroom and scanner software fill them in with the day a print was scanned or saved,
for example. A photo that only has those still gets its date taken from its name, and the created/scan date
is kept as it is.

**Dates that don't match the filename are corrected.** For example, a photo named "1933 …" that other
software dated 2007 is re-dated to 1933 from its name. These show as **Will be re-dated** in the preview, with
the old and new date, and you can keep any of them with **Don't change**. To leave all of them alone, untick
**Correct dates that don't match the filename** in the app (or use `--keep-mismatched` on the command line).

- **What counts as a match:** for a year in the name, the same year. For a decade ("1880s"), any year in that
  decade. For a full date, the same day, give or take one, because phone and camera names are sometimes in
  a different time zone from the photo's own date.
- **The "last modified" date is kept.** Your file manager may show it as "Image Date Time". It's when the
  file was last saved or scanned, not when the photo was taken.

There are more safeguards:

- If a file's metadata can't be read, the file is skipped.
- When adding a date to a photo that has none, a date tag is only filled in if it's empty.
- **Every photo is checked after writing.** It's read back to confirm its date taken is the one planned and
  agrees with its filename. Any that don't are marked as failed in the Finished window and the report.

## Backups

By default, each changed photo gets a backup copy saved next to it, named `photo.jpg_original`.

When you're happy with the results, delete the backups:

```bash
exiftool -delete_original! -r "/path/to/photos"
```

To undo instead, put the originals back:

```bash
exiftool -restore_original -r "/path/to/photos"
```

## Command line

Give `photo-dater` a path and it finds the photos with no date metadata, shows a preview of what will
change, then asks before writing anything:

```bash
photo-dater /mnt/nas/photos
```

```
Checked 12 photos: 10 have no date, 2 already have one.

=== PREVIEW: 7 photos will get a date ===
  1998 Christmas at home.jpg  ->  1998-01-01 12:00   (year '1998' from filename)
  2004-07 Cornwall 012.jpg    ->  2004-07-01 12:00   (year+month '2004-07' from filename)
  IMG_20150612_143201.jpg     ->  2015-06-12 14:32:01   (date+time '20150612_143201' from filename)
  ...

=== 3 photos can't be dated - not changed ===
  Holiday 1999-2001.jpg  ambiguous: several years (1999, 2001)
  IMG_1998.JPG           number looks like a camera file number, not a year

Apply these changes to 7 photos? [y/N]
```

If some photos already have a date that doesn't match their name, the preview lists a few, and
`--redo-mismatched` will replace them (the preview shows `current -> new` first).

Before running it for real on thousands of photos, you can try it on copies:

```bash
photo-dater /mnt/nas/photos --test
```

```
=== TEST ON COPIES - your original photos have not been changed ===
Copied 3 photos (one of each type) to:
  /home/you/Pictures/Photo Dater test 2026-11-29 07.58.40

  JPEG  1998 Christmas.jpg  ✓ dated: date taken is now 1998-01-01 12:00  (5 of 5 tags as previewed)
  PNG   2005 garden.png     ✓ dated: date taken is now 2005-01-01 12:00  (5 of 5 tags as previewed)
  TIFF  2007 scan.tif       ✓ dated: date taken is now 2007-01-01 12:00  (5 of 5 tags as previewed)
```

Add `--details` to see every tag's current and new value for each file:

```
  2011 edited.jpg             ->  2011-01-01 12:00   (year '2011' from filename)
      EXIF DateTimeOriginal (date taken)    (empty)              ->  2011:01:01 12:00:00
      EXIF CreateDate                       (empty)              ->  2011:01:01 12:00:00
      EXIF ModifyDate                       2014:08:08 10:00:00  (already set - kept)
      XMP DateCreated                       (empty)              ->  2011
      XMP CreateDate                        (empty)              ->  2011:01:01 12:00:00
      Backup copy                           saved as 2011 edited.jpg_original
```

| Flag | What it does |
|------|--------------|
| `--details` | Show every tag change per file in the preview. |
| `--preview` | Preview only. It never asks and never writes. |
| `--test [FOLDER]` | Try the changes on **copies** of one photo of each file type, in `FOLDER` (by default a new folder in `~/Pictures`), then check them. Your photos are not changed. |
| `--apply` | Write without asking. For scripts and scheduled jobs. |
| `--show-all` | List every file. By default it shows the first 100 in each group. |
| `--gui` | Open the app window on the folder instead. |
| `--use-folder-names` | Take the year from the folder name when the filename has none. |
| `--default-month M` | Month to use when only the year is known. |
| `--default-day D` | Day to use when only the year is known. |
| `--no-backup` | Don't keep `_original` backup copies. |
| `--local-copies` | Work on copies in `/tmp`, then save them back. Faster for photos on a NAS. |
| `--set-file-time` | Also set the file's modified date. |
| `--include-videos` | Also process mp4 and mov files. |
| `--exclude FOLDER` | Leave out a folder and everything in it. Repeat it for more. A path such as `"Holidays/2019 edits"` means that folder (relative to the photos folder); a plain name or pattern such as `Screenshots` or `"*edits*"` means every folder with that name. |
| `--report FILE` | Where to save the CSV list. The default is `photo_dater_report.csv`. |
| `--report-dir FOLDER` | Where to save the report after writing. The default is `~/Documents/Photo Dater reports`. |
| `--keep-mismatched` | Leave photos alone even when their existing date doesn't match their name. By default those are corrected from the name. |
| `--redo-all` | Also re-date **all** photos that already have a date, from their names. |

The CSV report lists every photo and its exact changes. If the command isn't run in an interactive
terminal (for example, from cron), it previews only unless you add `--apply`.

## Automatic builds and releases

Every push to GitHub runs `.github/workflows/build.yml`:

- **Linux:** runs the tests, builds the `.deb`, installs it and runs it, then tests the apt repository:
  adds it, installs with `apt-get install photo-dater`, removes and purges it, and checks that a tampered
  repository is refused.
- **macOS:** builds `Photo Dater.app` as one app for Intel and Apple Silicon, then:
  - checks it uses the ExifTool built into the app
  - runs the end-to-end tests against the built app
  - launches it, and drives the window through a full session with screenshots
- **Windows:** builds the app with ExifTool built in, and its setup program, then:
  - runs the end-to-end tests against the built app
  - launches it, and drives the window through a full session with screenshots
  - installs the setup program, lets the updater upgrade it to a fake newer version, then uninstalls it

The `.deb`, `.dmg`, Windows setup program and screenshots are saved with each run (open the repository's **Actions** tab).

**Releases are automatic.** When a build of `main` passes every check (commit authorship, Linux, Mac and Windows),
it reads the version from `__version__` in `photo_dater.py`. If that version hasn't been released yet, it
publishes a release on the **Releases** page, for example `v1.5.0`. The release has:

- the Mac `.dmg`, Windows setup program and Linux `.deb` attached,
- the apt repository files (`Packages`, `Release`, `InRelease`, the public key and the source file),
  signed with the key in the `APT_SIGNING_KEY` secret. A release is never published without them, so
  `apt update` never breaks,
- install instructions, and
- a list of the changes since the previous release, taken from the commit messages.

To make a new release, just raise `__version__` (a fix: `1.5.0` → `1.5.1`; a new feature: `1.5.1` → `1.6.0`)
and push to `main`. Pushes that don't change the version, such as docs or test changes, don't make a new
release, and a build that fails never publishes one.

If GitHub has no Mac machine free, the Mac build can be cancelled after waiting about 15 minutes, and then
no release is made. Re-run the failed job from the **Actions** tab; the release is published when it passes.

## Contributing

Changes to `main` go through pull requests. A pull request can be merged when:

- the automatic checks pass (commit authorship, Linux, Mac and Windows builds and tests), and
- a code owner (see `.github/CODEOWNERS`) has approved it.

Dependabot opens pull requests to keep the build's dependencies up to date. To report a security problem,
see `SECURITY.md`.

## Licence

Photo Dater is released under the MIT licence: see `LICENSE`.

## Files

- `photo_dater.py`: the date logic and command line.
- `photo_dater_gui.py`: the app window.
- `build-deb.sh`: builds the `.deb` package.
- `apt/`: the apt repository's public key and source file (the `.deb` installs both).
  `.github/scripts/apt-repo.sh` makes the signed index for each release.
- `tests/apt_repo_test.sh`: end-to-end test of the apt repository, with a local copy of it.
- `mac/`: the Mac app build (`build-mac.sh`, PyInstaller spec and app entry point).
- `windows/`: the Windows app build (`build-windows.sh`, PyInstaller spec and Inno Setup script for the
  setup program).
- `tests/smoke_test.py`: end-to-end test of the command line, or of a built Mac or Windows app.
- `tests/gui_smoke.py`: drives the app window through a full session and takes screenshots.
- `icons/`: the app icon as SVG and as PNGs from 16 to 512 px. The `.deb` installs them into the system
  icon theme, so Photo Dater has its icon in the applications menu, the dock and taskbar, and Alt-Tab.
  If you edit the SVG, run `icons/make-icons.sh` to re-render the PNGs and the Windows `.ico`.
