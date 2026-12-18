# yanktrackmachine

A small PySide6 front end for spotDL.

## Run

```bat
python -m pip install -r requirements.txt
python main.py
```

spotDL must also be available on `PATH` when running from source.

## Build

```bat
build.bat
```

The packaged application is created as `dist\yanktrackmachine.exe`. It is a
self-contained executable and does not require keeping a separate `_internal`
folder beside it.

Do not run or copy an executable from an older `dist\yanktrackmachine`
folder or from `build\yanktrackmachine`. The current build is only
`dist\yanktrackmachine.exe`. `build.bat` removes both intermediate/confusing
folder layouts after a successful build. Launch `dist\yanktrackmachine.exe`
directly.

If Windows reports "Failed to load Python DLL" from `_internal\python311.dll`,
the file being launched is from an old onedir/build layout. Download or copy
the current top-level `yanktrackmachine.exe`; do not use the old
folder/executable.

For tracks, Spotify and YouTube Music links are paired in line order. If no YouTube Music links are entered, spotDL performs its normal YouTube Music search. For artists and albums, enter Spotify links only; spotDL handles audio matching automatically.

When Opus is selected, the app passes spotDL `--bitrate disable`, which skips conversion for Opus output. This is spotDL's no-conversion mode; source availability and spotDL/ffmpeg behavior still determine whether a raw source can be copied directly.
