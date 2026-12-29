# TubeSaver

Paste a YouTube link and save it as video, a Short, music or an image.

**Website:** <https://bibek-cse.github.io/tubesaver/>

- **Video and Shorts:** 144p to 4K in MP4, WebM or MKV, with optional subtitles, silent video and trimming
- **Music:** MP3 (128, 192 or 320 kbps), M4A, Opus or WAV, with cover art where the format allows
- **Images:** covers and still frames
- **Playlists:** up to 50 items at a time

## How it works

A web page can't pull video files out of YouTube, so the real work happens in a small free app on your own device. `tubesaver.py` opens the TubeSaver screen in your browser, with a Download button, live progress and a list of your downloads. Files are saved to a `TubeSaver` folder inside Downloads.

First, download [`tubesaver.py`](tubesaver.py) from this repository into your Downloads folder. Then follow the steps for your device.

## Android

Set it up once:

1. Install Termux from F-Droid or its GitHub page. Open it, run this, and allow file access:

   ```sh
   termux-setup-storage
   ```

2. Install TubeSaver and add it to Share:

   ```sh
   pkg install -y python && python ~/storage/downloads/tubesaver.py --setup
   ```

Then, for every video:

1. In the YouTube app, tap **Share**, then **More**, then **Termux**. TubeSaver starts and opens with the video filled in.
2. Pick a combination and tap **Download**.

You can also open Termux and type `tubesaver`. Keep Termux open while something is downloading. If Android stops it in the background, set Termux's battery use to **Unrestricted**.

You can also open <https://bibek-cse.github.io/tubesaver/> in Chrome and choose **Add to Home screen**, then **Install**. **TubeSaver** then appears in the Share menu under its own name. Download hands the video to the app, so TubeSaver must already be running in Termux.

## Windows

1. Install Python, Node.js and ffmpeg (needed only once):

   ```bat
   winget install Python.Python.3.13 OpenJS.NodeJS.LTS Gyan.FFmpeg
   ```

2. Open a new Command Prompt and add the download engine:

   ```bat
   py -m pip install -U yt-dlp yt-dlp-ejs mutagen
   ```

3. Start the app. Your browser opens by itself:

   ```bat
   py %USERPROFILE%\Downloads\tubesaver.py
   ```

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

If every video fails, run step 2 for your device again.

## Changing the code

`index.html` is the screen and `engine.py` is the local server. `manifest.webmanifest`, `sw.js` and the icons make the hosted site installable. After editing either one, run `python build.py` to rebuild `tubesaver.py`.

## What you can save

Use this for your own uploads, Creative Commons videos, and anything you have permission to save. YouTube's terms don't allow downloading other videos without permission. TubeSaver isn't connected to YouTube, and it can't open private, paid or DRM-protected videos.
