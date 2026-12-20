# 8. Build and release

How the Python source becomes **NeoN PC Monitor.exe**, where it's installed, how it starts with Windows,
and how to swap in a new build without losing your history.

← Back to [README](README.md)

---

## 8.1 Requirements (build machine only)

| Need | Version used |
|------|--------------|
| Python | 3.12 |
| Packages | `pillow`, `numpy`, `matplotlib`, `psutil`, `pywin32`, `pyinstaller` (6.22) |

People who only use the app need none of these. The exe has its own Python inside `_internal\`.

## 8.2 Build command

Run from the project folder. `B` is any scratch folder for the build output.

```powershell
python -m PyInstaller --noconfirm --onedir --windowed --name "NeoN PC Monitor" `
  --icon "$PWD\duck.ico" `
  --hidden-import win32com.propsys --hidden-import win32com.shell --hidden-import win32timezone `
  --exclude-module tensorflow --exclude-module keras --exclude-module tensorboard `
  --distpath "$B\dist" --workpath "$B\work" --specpath "$B" app.py
```

| Option | Why |
|--------|-----|
| `--onedir` | Starts fast; one-file builds unpack to a temp folder on every launch |
| `--windowed` | No console window |
| `--icon` (absolute path) | The duck. It has to be absolute because `--specpath` points somewhere else |
| `--hidden-import …` | Modules pywin32 loads at runtime that PyInstaller can't find on its own (shortcut properties, shell, timezones) |

The output is `$B\dist\NeoN PC Monitor\` containing `NeoN PC Monitor.exe` and `_internal\`.

## 8.3 Install folder

```
pc-power-monitor\NeoN PC Monitor\
├── NeoN PC Monitor.exe      ← the program
├── _internal\               ← Python + libraries (replaced on every update)
├── usage.db                 ← YOUR HISTORY (never replace)
├── config.json              ← YOUR SETTINGS (never replace)
├── duck.ico                 ← made on first run
└── .no-autostart            ← only if you turned off "Start with Windows"
```

When frozen, the app keeps its data next to the exe (`HERE = folder of the exe`), so the folder can be
moved as a whole. If you move it, delete the two shortcuts and they'll be made again on the next start.

## 8.4 Shortcuts and first run

On every start of the exe, `install()`:

1. creates **Start Menu → NeoN PC Monitor** (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\NeoN PC Monitor.lnk`) if it's missing;
2. creates **Startup\NeoN PC Monitor.lnk** if it's missing, unless `.no-autostart` exists;
3. deletes the old script-era `Startup\PC Power Monitor.cmd`.

Each shortcut carries the duck icon and the AppUserModelID `NeoN.PCPowerMonitor`, so Windows groups the
window, the taskbar button and the shortcut as one app. Turning off *Start with Windows* in Settings deletes
the Startup shortcut and creates `.no-autostart`, so it isn't put back.

## 8.5 Updating a running install (swap)

1. **Build** (§8.2) and run `python test_power.py`. Every line must say *passed*.
2. **Close the app:** Settings → General → *Quit NeoN PC Monitor* (or end `NeoN PC Monitor.exe`). It saves on
   exit, and at most the last 5 s of readings are lost.
3. **Replace only** `NeoN PC Monitor.exe` and `_internal\` with the new build. **Don't touch `usage.db`
   or `config.json`.**
4. **Start** the exe from the Start Menu, or by double-clicking it.

> **Don't run `app.py` while the exe is running.** The single-instance lock would show the running exe instead.
> And if you run the script *instead of* the exe, it uses the project-root `usage.db`, which is an
> old backup, not your live history.

## 8.6 Single instance

The app creates the named mutex `PCPowerMonitor.SingleInstance`. A second launch sets the event
`PCPowerMonitor.Show` and exits; the running copy sees it within about 0.3 s and brings its window to the
front. These internal names didn't change when the app was renamed, so old and new builds still recognise
each other.

## 8.7 Uninstall

1. Quit the app.
2. Delete the Start Menu and Startup shortcuts named *NeoN PC Monitor*.
3. Delete the `NeoN PC Monitor` folder. Copy `usage.db` somewhere first if you want to keep your history.

Nothing is written to the registry.

Next: [Testing](09-testing.md).
