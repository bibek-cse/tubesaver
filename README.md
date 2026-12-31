# TubeSaver

Paste a YouTube link and save it as video, a Short, music or an image.

**Website:** <https://bibek-cse.github.io/tubesaver/>

- **Video and Shorts:** 144p to 4K in MP4, WebM or MKV, with optional subtitles, silent video and trimming
- **Music:** MP3 (128, 192 or 320 kbps), M4A, Opus or WAV, with cover art where the format allows
- **Images:** covers and still frames
- **Playlists:** up to 50 items at a time

## How it works

A web page can't pull video files out of YouTube, so the real work happens in a small free app on your own device. `tubesaver.py` opens the TubeSaver screen in your browser, with a Download button, live progress and a list of your downloads. Files are saved to a `TubeSaver` folder inside Downloads.

## One-time setup

Open [TubeSaver](https://bibek-cse.github.io/tubesaver/) and tap **Install**. The website detects Android or Windows. You can also choose your device manually in the setup panel. Installing a browser shortcut alone doesn't install the download engine.

### Android

1. Open the [Termux installer page](https://f-droid.org/packages/com.termux/), install Termux and open it.
2. In TubeSaver, tap **Copy setup command**. Paste it into Termux, press Enter and allow storage access. This installs the tools, creates the TubeSaver command and opens the app.
3. Next time, use **Share → Termux** from YouTube or type `tubesaver` in Termux. Keep Termux running during downloads. Setup preserves any custom Termux share handler.

### Windows

1. **Install** downloads [TubeSaver-Setup.cmd](TubeSaver-Setup.cmd). Open the downloaded file and approve the prompts. Windows needs WinGet (App Installer) if Python or FFmpeg is missing.
2. Setup verifies the app file, installs Python and FFmpeg if needed, installs yt-dlp, EJS, Mutagen and Deno in a private environment under `%LOCALAPPDATA%\TubeSaver`, creates a desktop shortcut and launches TubeSaver.
3. Next time, use the desktop shortcut. Keep the console open while downloading.

### Try a link

Paste your own video URL into the local app, pick a format and tap **Download**. If you already pasted a link on the website, return there after setup and tap **Download** to transfer it and your choices, then confirm in the local app.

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

TubeSaver updates [yt-dlp](https://github.com/yt-dlp/yt-dlp), its download engine, once a day. If a download fails, it checks for a newer engine, tries again, and then tries a simpler version. If it still fails, the list of downloads says why, with a **Try again** button.

Some videos can't be saved: private, members-only, paid, DRM-protected and age-restricted videos, videos blocked in your country, and live streams that haven't ended. YouTube also refuses some networks for a while.

If every video fails, repeat setup for your device.

## Changing the code

`index.html` is the screen and `engine.py` is the local server. `manifest.webmanifest`, `sw.js` and the icons make the hosted site installable. After editing either one, run `python build.py` to rebuild `tubesaver.py` and refresh the hash in `TubeSaver-Setup.cmd`.

## What you can save

Use this for your own uploads, Creative Commons videos, and anything you have permission to save. YouTube's terms don't allow downloading other videos without permission. TubeSaver isn't connected to YouTube, and it can't open private, paid or DRM-protected videos.
