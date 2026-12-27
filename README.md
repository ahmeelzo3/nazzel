# Nazzel

Playlist downloader for Windows: Python, yt-dlp and a PySide6 / QML interface.

## Download
**[Download Nazzel-Setup.exe](https://github.com/ahmeelzo3/nazzel/raw/main/dist/Nazzel-Setup.exe)** (Windows 64-bit, about 29 MB)

1. Run the file, then click Next and Finish.
2. The installer is not code-signed. If Windows SmartScreen appears, choose **More info**, then **Run anyway**.
3. The first run needs an internet connection to download ffmpeg and deno.

## Features
- Thumbnails and estimated size per video for the chosen quality
- Prefers H.264 + AAC (up to 1080p) so files play in common players
- MP3 audio, subtitles, DNS over HTTPS, connection test
- Downloads ffmpeg and deno once, on first run

## Run from source (Python 3.12+)
    pip install -r requirements.txt pillow
    python make_icons.py
    python src/nazzel.py

## Layout
- `src/nazzel.py`  UI controller and list model
- `src/Main.qml`   interface
- `src/engine.py`  work that runs in separate processes
- `src/core.py`    formats, DNS, ffmpeg/deno setup
- `make_icons.py`  draws the logo and the Windows icon
- `installer/nazzel.nsi`  NSIS script. It expects a `stage/` folder with `python/` (a Windows
  Python with the requirements installed) and `app/` (a copy of `src/`).

Download only content you have the right to download.
