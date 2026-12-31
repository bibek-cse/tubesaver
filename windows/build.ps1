$ErrorActionPreference = 'Stop'
$root = (New-Item -ItemType Directory -Path payload -Force).FullName
# ICO supports embedded PNG. Preserve the original projector logo pixel for pixel.
$png = [IO.File]::ReadAllBytes((Resolve-Path 'icon-192.png').Path)
[byte[]]$ico = @(0,0,1,0,1,0,192,192,0,0,1,0,32,0) + [BitConverter]::GetBytes([int]$png.Length) + @(22,0,0,0) + $png
[IO.File]::WriteAllBytes("$root\TubeSaver.ico",$ico)
$py = python -c "import sys; print(sys.base_prefix)"
Copy-Item "$py\python*.exe","$py\*.dll","$py\LICENSE.txt","tubesaver.py","windows\start.pyw" $root
Copy-Item "$py\DLLs" $root -Recurse
robocopy "$py\Lib" "$root\Lib" /E /XD site-packages __pycache__ test idlelib tkinter /NFL /NDL /NJH /NJS
if ($LASTEXITCODE -ge 8) {throw "Python copy failed"}
python -m pip install --no-compile --target "$root\Lib\site-packages" yt-dlp yt-dlp-ejs mutagen pip
if ($LASTEXITCODE) {throw "Download engine setup failed"}
npm install --ignore-scripts --no-audit --no-fund @deno/win32-x64
if ($LASTEXITCODE) {throw "Deno setup failed"}
Copy-Item node_modules\@deno\win32-x64\deno.exe $root
choco install ffmpeg -y --no-progress
if ($LASTEXITCODE) {throw "FFmpeg setup failed"}
foreach ($exe in 'ffmpeg.exe','ffprobe.exe') {
    $file = Get-ChildItem "$env:ChocolateyInstall\lib\ffmpeg" -Filter $exe -Recurse | Select-Object -First 1
    Copy-Item $file.FullName $root
}
Push-Location $root
& .\python.exe -c "import tubesaver; problems=tubesaver.health({})['problems']; assert not problems, problems"
if ($LASTEXITCODE) {throw "Bundled tools failed health check"}
Pop-Location
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /Qp windows\setup.iss
if ($LASTEXITCODE) {throw "Installer build failed"}
