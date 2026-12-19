# yt-dlp web UI + Android APK

A local web UI for [yt-dlp](https://github.com/yt-dlp/yt-dlp), plus an Android app that
runs the same UI in a WebView using embedded Python ([Chaquopy](https://chaquo.com/chaquopy/)).

## Desktop

```bat
python webui\server.py
```

or double-click `webui\run.bat`. It opens <http://127.0.0.1:8765>. Downloads land in
`downloads/` next to the repo by default (`--output-dir` to change it).

Options:

```
python webui/server.py --port 8765 --output-dir D:\Videos --no-browser
```

Requires Python 3.11+ and this yt-dlp checkout (the UI imports it directly).

## Android APK

There is no Android SDK in this workspace, so the APK is built by GitHub Actions:

1. Push to GitHub (the `Build APK` workflow runs on changes to `android/`, `webui/` or `yt_dlp/`,
   or start it manually with **Actions -> Build APK -> Run workflow**).
2. Open the workflow run and download the `yt-dlp-webui-debug-apk` artifact.
3. Install the APK with `adb install app-debug.apk` or by opening it on the phone
   (allow "install unknown apps" for your file manager/browser).

The app embeds Python 3.12 (via Chaquopy), the `yt_dlp` package from this checkout, and the
shared `webui/` server. Downloads go to the app's external files directory
(`Android/data/com.ytdlp.webui/files/`) and can be shared from the Library list.

Local build (if you have JDK 17 + Android SDK 35 + Gradle 8.9):

```bash
cd android
gradle assembleDebug
```

The Gradle build copies `yt_dlp/` and `webui/` into the APK automatically.

## Limitations

- No ffmpeg is bundled. Video-only + audio streams can't be merged on the phone; the UI
  labels those formats "(video only, no sound)". Audio-only downloads work fine.
- YouTube's JS challenges may need an external JS runtime (`yt-dlp-ejs` + Deno) which isn't
  available in the embedded environment, so some YouTube formats may be missing.
- The UI binds to `127.0.0.1` only; nothing is exposed to the network.
