# Trayium

The notification area's icons, for a desktop without the Windows taskbar. Part of the ium family; runs on its own or inside Corium.

- Every program's tray icon in a small card: left and right click work as in the Windows tray.
- Drag an icon to put it where you want it; the places are kept, also for programs that are not running.
- On Corium's bar: a small arrow in the right capsule opens the card under it.
- Middle click asks to close the program. One that runs as administrator or as a service needs Windows' permission.
- The Windows taskbar keeps its tray as before: Trayium passes everything on to it.

Open it from its tray icon, with Ctrl+Alt+U, or with `trayium --show` (`--here` opens it at the pointer, for a bar's button).

## How it works

Programs give their tray icons to the first window of the class `Shell_TrayWnd`. Trayium's helper (`src/trayium/helper.py`) opens an
invisible window of that class in front of Explorer's, reads the icons and passes every message on to Explorer unchanged.
It runs in a process of its own, without Qt, because programs wait for its answer. When it starts, it asks every program to give its
icons again, as Explorer does after a restart.

Only one program can hold the tray this way. If another one stands in front of Trayium's helper (an older tray tool, for example),
the card says which program it is and stays empty.

Explorer's own icons (volume, network, battery) are not shown: Explorer draws them itself and they do nothing elsewhere.

## Installing it

Windows 10 (1809) or later, 64-bit. With [Corium](https://github.com/MuratBicici/Corium), add Trayium from Corium's list; that is the smallest download.
On its own: download `Trayium-<version>-setup.exe` from the latest release and open it; no administrator rights are needed.
The files are not signed, so Windows may say that it does not know the publisher. The portable zip runs from any folder and keeps its data there.

## Settings and updates

The size of the icons, and whether the middle click closes a program. Alone, the settings also hold the shortcut, the language, the look of the ium family (dark or light, the wallpaper's colours or your
own) and the updates; inside Corium those last two are in Corium's settings.

An installed Trayium looks once a day on GitHub for a new version and changes over while its window is closed. The settings can turn that into a question, or off.
It is a plain download: nothing about you or your computer is sent. Run from source, it looks for nothing.

## Development

    py -3.12 -m venv .venv
    .venv\Scripts\pip install -e ..\iumkit -e .[dev]
    .venv\Scripts\python -m trayium --show
    .venv\Scripts\python -m pytest -q
    .venv\Scripts\pyinstaller --noconfirm packaging\trayium.spec

The tests run the helper under a window class of another name, so they do not take the tray from Explorer.

MIT licence. See THIRD_PARTY.md for the software in the released files and the methods adapted from YASB.
