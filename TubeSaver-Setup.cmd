@echo off
setlocal
set "TS_SETUP=%~f0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $src=Get-Content -LiteralPath $env:TS_SETUP -Raw; & ([scriptblock]::Create(($src -split '# BEGIN POWERSHELL',3)[2]))"
if errorlevel 1 (
  echo Setup failed. Check the error above and try again.
  pause
  exit /b 1
)
exit /b 0
# BEGIN POWERSHELL
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'TubeSaver'
New-Item -ItemType Directory -Force -Path $root | Out-Null
Set-Location -LiteralPath $root
function Install-Tool($id) {
    if (!(Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw 'Install App Installer from Microsoft Store to enable WinGet and retry.'
    }
    winget.exe install --id $id --exact --source winget
    if ($LASTEXITCODE -ne 0) { throw "Could not install $id." }
    $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
}
function Find-Python {
    foreach ($exe in 'py.exe','python.exe') {
        $cmd = Get-Command $exe -ErrorAction SilentlyContinue
        if (!$cmd -or $cmd.Source -like '*\Microsoft\WindowsApps\python.exe') { continue }
        $path = & $cmd.Source -c "import sys; print(sys.executable if sys.version_info >= (3,10) else '')"
        if ($LASTEXITCODE -eq 0 -and $path) { return $path }
    }
}
Write-Host 'Downloading TubeSaver...'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Invoke-WebRequest -UseBasicParsing 'https://bibek-cse.github.io/tubesaver/tubesaver.py' -OutFile 'app.tmp'
if ((Get-FileHash 'app.tmp' -Algorithm SHA256).Hash -ne 'd359e8491b18b8dd2a0f75cbab63908efac997d1c9e14a06445aebf338ba0f95') {
    throw 'The app and installer versions differ. Download the latest installer and try again.'
}
if (!(Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) { Install-Tool 'Gyan.FFmpeg' }
if (!(Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) { throw 'FFmpeg missing. Restart Windows and retry setup.' }
$python = Join-Path $root 'venv\Scripts\python.exe'
if (!(Test-Path $python)) {
    $base = Find-Python
    if (!$base) { Install-Tool 'Python.Python.3.13'; $base = Find-Python }
    if (!$base) { throw 'Could not find Python 3.10 or newer.' }
    & $base -m venv venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the TubeSaver environment.' }
}
& $python -m pip install --upgrade yt-dlp yt-dlp-ejs mutagen deno
if ($LASTEXITCODE -ne 0) { throw 'Could not install download tools.' }
Move-Item -Force app.tmp tubesaver.py
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'TubeSaver.lnk'))
$link.TargetPath = $python
$link.WorkingDirectory = $root
$link.Arguments = 'tubesaver.py'
$link.Save()
Write-Host 'TubeSaver is ready. Use the desktop shortcut next time.'
Start-Process -FilePath $python -ArgumentList 'tubesaver.py' -WorkingDirectory $root
