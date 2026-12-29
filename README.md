# TubeSaver

Paste a YouTube link and save it as video, a Short, music or an image.

- **Video and Shorts:** 144p to 4K in MP4, WebM or MKV, with optional subtitles, silent video and trimming
- **Music:** MP3 (128, 192 or 320 kbps), M4A, Opus or WAV, with cover art where the format allows
- **Images:** covers and still frames
- **Playlists:** up to 50 items at a time

## How it works

A web page can't pull video files out of YouTube, so the real work happens in a small free app on your own device. `tubesaver.py` opens the TubeSaver screen in your browser, with a Download button and live progress. Files are saved to a `TubeSaver` folder inside Downloads.

First, download [`tubesaver.py`](tubesaver.py) from this repository into your Downloads folder. Then follow the steps for your device.

## Android

1. Install Termux from F-Droid or its GitHub page, open it, and allow file access:

   ```sh
   termux-setup-storage
   ```

2. Install the tools (needed only once):

   ```sh
   pkg install -y python ffmpeg nodejs && pip install -U yt-dlp yt-dlp-ejs mutagen
   ```

3. Start the app, then open <http://localhost:8765> in your browser:

   ```sh
   python ~/storage/downloads/tubesaver.py
   ```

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
   sudo apt install -y python3-venv nodejs ffmpeg
   ```

2. Set up the download engine:

   ```sh
   python3 -m venv ~/.tubesaver && ~/.tubesaver/bin/pip install -U yt-dlp yt-dlp-ejs mutagen
   ```

3. Start the app. Your browser opens by itself:

   ```sh
   ~/.tubesaver/bin/python ~/Downloads/tubesaver.py
   ```

## If downloads stop working

Run step 2 for your device again. It updates [yt-dlp](https://github.com/yt-dlp/yt-dlp), the download engine, to match changes at YouTube.

## Changing the code

`index.html` is the screen and `engine.py` is the local server. After editing either one, run `python build.py` to rebuild `tubesaver.py`.

## What you can save

Use this for your own uploads, Creative Commons videos, and anything you have permission to save. YouTube's terms don't allow downloading other videos without permission. TubeSaver isn't connected to YouTube, and it can't open private, paid or DRM-protected videos.
