$ErrorActionPreference = 'Stop'
$taskRoot = $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    & python.exe -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 veya daha yenisi gerekli.' }
}
& $taskPython -m pip install -r requirements.txt -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw 'Motor bagimliliklari kurulamadi.' }
$taskStage = Join-Path ([IO.Path]::GetTempPath()) ('ArtakalanBuild-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $taskStage | Out-Null
try {
    & $taskPython -m PyInstaller --noconfirm --distpath (Join-Path $taskStage 'engine') --workpath (Join-Path $taskStage 'work') worker.spec
    if ($LASTEXITCODE -ne 0) { throw 'Motor paketlenemedi.' }
    $taskOutput = Join-Path $taskRoot 'dist\Artakalan'
    & dotnet publish Desktop\Artakalan.Desktop.csproj -c Release -r win-x64 --self-contained true -o $taskOutput --nologo -p:PublishSingleFile=false -p:NuGetAudit=false --ignore-failed-sources
    if ($LASTEXITCODE -ne 0) { throw 'Windows arayuzu derlenemedi. .NET 10 SDK gereklidir.' }
    $taskEngine = Join-Path $taskOutput 'engine'
    New-Item -ItemType Directory -Path $taskEngine -Force | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $taskStage 'engine\Artakalan.Engine') | Copy-Item -Destination $taskEngine -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $taskRoot 'README.md') -Destination (Join-Path $taskOutput 'README.md') -Force
    Copy-Item -LiteralPath (Join-Path $taskRoot 'Desktop\Assets\Artakalan.ico') -Destination (Join-Path $taskOutput 'Artakalan.ico') -Force
    & $taskPython (Join-Path $taskRoot 'collect_licenses.py') $taskOutput
    if ($LASTEXITCODE -ne 0) { throw 'Lisans dosyalari paketlenemedi.' }
    $taskShortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $taskRoot 'Artakalan.lnk'))
    $taskShortcut.TargetPath = Join-Path $taskOutput 'Artakalan.exe'
    $taskShortcut.WorkingDirectory = $taskRoot
    $taskShortcut.Description = 'Artakalan - uygulama izlerini incele'
    $taskShortcut.IconLocation = (Join-Path $taskOutput 'Artakalan.ico') + ',0'
    $taskShortcut.Save()
    Write-Output "Hazir: $taskOutput\Artakalan.exe"
}
finally {
    $taskResolvedStage = [IO.Path]::GetFullPath($taskStage)
    $taskTempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\') + '\'
    if ($taskResolvedStage.StartsWith($taskTempRoot, [StringComparison]::OrdinalIgnoreCase) -and ([IO.Path]::GetFileName($taskResolvedStage) -match '^ArtakalanBuild-[0-9a-f]{32}$')) {
        Remove-Item -LiteralPath $taskResolvedStage -Recurse
    }
}
