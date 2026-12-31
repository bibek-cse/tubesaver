# TubeSaver

[**Install TubeSaver**](https://bibek-cse.github.io/tubesaver/) · [Android APK](https://github.com/bibek-cse/tubesaver/releases/latest/download/TubeSaver.apk) · [Windows installer](https://github.com/bibek-cse/tubesaver/releases/latest/download/TubeSaver-Setup.exe)

## Android

1. Tap **Install**, open **TubeSaver.apk** and confirm the Android installation prompt. Your phone may ask for permission to install apps from that browser.
2. In YouTube, tap **Share → TubeSaver**. Or open TubeSaver and paste a link.
3. Choose a format and tap **Download**. Keep the app open until it finishes.

Works on Android 10 or newer on ARM phones and tablets. The app accepts single videos and Shorts. Use the same animated interface and format presets as the website. The app also supports image downloads, trimming and audio settings. The available quality depends on the source. Files appear in **Downloads → TubeSaver**. No Termux or separate downloads are needed.

## Windows

1. Tap **Install** and open **TubeSaver-Setup.exe**. The installer adds a desktop shortcut and opens TubeSaver in your browser.
2. Paste your YouTube link, choose a format and click **Download**.

The x64 installer includes Python, FFmpeg, Deno and the download engine. The local server runs in the background on your device until you sign out. To reopen the screen, use the desktop shortcut. The desktop version also supports playlists, thumbnails, trimming, subtitles and additional formats.

## Preview builds

These builds are distributed through [GitHub Releases](https://github.com/bibek-cse/tubesaver/releases/latest). Check the source and the published SHA256SUMS before installing. Windows builds are unsigned. Android builds use a temporary signing key unless a persistent key has been configured. An update signed with a different key requires uninstalling the old app first.

## Other platforms

For Mac or Linux, download [tubesaver.py](tubesaver.py) into Downloads first.

## Mac

1. Install the tools with Homebrew (needed only once):

   ```sh
   brew install python node ffmpeg
   ```

2. Set up the download engine:

   ```sh
   python3 -m venv ~/.tubesaver && ~/.tubesaver/bin/pip install -U yt-dlp yt-dlp-ejs mutagen
   ```

3. Start the app. Your browser opens by itself:

   ```sh
   ~/.tubesaver/bin/python ~/Downloads/tubesaver.py
   ```

## Linux

1. Install the tools (needed only once). This is for Debian and Ubuntu:

   ```sh
   sudo apt install -y python3-venv ffmpeg
   ```

2. Set up the download engine:

   ```sh
   python3 -m venv ~/.tubesaver && ~/.tubesaver/bin/pip install -U yt-dlp yt-dlp-ejs mutagen deno
   ```

3. Start the app. Your browser opens by itself:

   ```sh
   ~/.tubesaver/bin/python ~/Downloads/tubesaver.py
   ```

## When a video doesn't download

The desktop version updates [yt-dlp](https://github.com/yt-dlp/yt-dlp), its download engine, once a day. If a download fails, it checks for a newer engine, tries again, and then tries a simpler version. If it still fails, the list of downloads says why, with a **Try again** button.

Some videos can't be saved: private, members-only, paid, DRM-protected and age-restricted videos, videos blocked in your country, and live streams that haven't ended. YouTube also refuses some networks for a while.

On Android, check for a newer APK release if every video fails.

## Changing the code

`index.html` is the screen and `engine.py` is the local server. `manifest.webmanifest`, `sw.js` and the icons make the hosted site installable. After editing either one, run `python build.py` to rebuild `tubesaver.py` and refresh the hash in `TubeSaver-Setup.cmd`.

The Android project is in `android/`. It uses [youtubedl-android](https://github.com/yausername/youtubedl-android) 0.18.1 (GPL-3.0), [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [FFmpeg](https://ffmpeg.org/). The Windows packaging scripts are in `windows/`. The installer workflow builds both targets, checks the Windows dependencies, signs and verifies the APK and publishes checksums. For repeat Android upgrades, set the Actions secrets ANDROID_KEYSTORE_BASE64 (base64 PKCS12 with one key) and ANDROID_STORE_PASSWORD (same password for key and store) before the first persistent release.

## What you can save

Use this for your own uploads, Creative Commons videos, and anything you have permission to save. YouTube's terms don't allow downloading other videos without permission. TubeSaver isn't connected to YouTube, and it can't open private, paid or DRM-protected videos.
