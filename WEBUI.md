# yt-dlp web UI + Android APK

A local web UI for [yt-dlp](https://github.com/yt-dlp/yt-dlp), plus an Android app that
runs the same UI in a WebView using embedded Python ([Chaquopy](https://chaquo.com/chaquopy/)).

## Desktop

```bat
python webui\server.py
```

or double-click `webui\run.bat`. It opens <http://127.0.0.1:8765>. Downloads land in
`downloads/` next to the repo by default (`--output-dir` to change it).

For merged video+audio downloads, either have `ffmpeg` on PATH or run
`python -m pip install -r webui\requirements.txt` (installs `imageio-ffmpeg`, which ships
an ffmpeg binary). Media info is cached for 15 minutes per URL; the ↻ button bypasses it.

Options:

```
python webui/server.py --port 8765 --output-dir D:\Videos --no-browser
```

Requires Python 3.11+ and this yt-dlp checkout (the UI imports it directly).

## Android APK

Download the latest build:
**[yt-dlp-webui-debug.apk](https://github.com/bnbcast/yt-dlp/releases/download/apk-latest/yt-dlp-webui-debug.apk)**
(from the [apk-latest release](https://github.com/bnbcast/yt-dlp/releases/tag/apk-latest)).

The APK is built by GitHub Actions and republished on every master build:

1. Push to GitHub (the `Build APK` workflow runs on changes to `android/`, `webui/` or `yt_dlp/`,
   or start it manually with **Actions -> Build APK -> Run workflow**).
2. The workflow uploads the APK as a run artifact and replaces the asset on the
   `apk-latest` release.
3. Install the APK with `adb install yt-dlp-webui-debug.apk` or by opening it on the phone
   (allow "install unknown apps" for your file manager/browser).

### Merging on Android

The app downloads video and audio separately and remuxes them with Android's own
`MediaMuxer` (`android/app/src/main/java/com/ytdlp/webui/MediaMerger.java`) - no ffmpeg binary
needed. It works for MP4 video + M4A audio; if the pair can't be muxed, the video is kept
(without sound) and the UI says so. Audio-only downloads always work.

## Batch downloads

In both the desktop and Android UI, open **Batch download**, paste one URL per line, choose
Video or Audio, and press **Download all**. Each line becomes its own tracked download.


The app embeds Python 3.12 (via Chaquopy), the `yt_dlp` package from this checkout, and the
shared `webui/` server. Downloads go to the app's external files directory
(`Android/data/com.ytdlp.webui/files/`) and can be opened or shared from the Library list.

Local build (if you have JDK 17 + Android SDK 35 + Gradle 8.9):

```bash
cd android
gradle assembleDebug
```

The Gradle build copies `yt_dlp/` and `webui/` into the APK automatically.

## Limitations

- Android merging uses the platform muxer, so it handles MP4/AVC video + M4A/AAC audio
  (the common YouTube combination). Other codec pairs are kept as video without sound.
- YouTube's JS challenges may need an external JS runtime (`yt-dlp-ejs` + Deno) which isn't
  available in the embedded environment, so some YouTube formats may be missing.
- The UI binds to `127.0.0.1` only; nothing is exposed to the network.
