$ErrorActionPreference = 'Stop'
$taskRoot = $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskDist = Join-Path $taskRoot 'dist'
$taskOutput = Join-Path $taskDist 'Artakalan'
if (Test-Path -LiteralPath $taskOutput) {
    throw "Mevcut dist/Artakalan korunuyor. Yeniden derlemeden once bu klasoru baska bir konuma tasiyin."
}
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
    $taskPublish = Join-Path $taskStage 'Artakalan'
    $taskPackages = Join-Path $taskStage 'nuget'
    & dotnet publish Desktop\Artakalan.Desktop.csproj -c Release -r win-x64 --self-contained true -o $taskPublish -p:RestorePackagesPath=$taskPackages --nologo -p:PublishSingleFile=false -p:NuGetAudit=false --ignore-failed-sources
    if ($LASTEXITCODE -ne 0) { throw 'Windows arayuzu derlenemedi. .NET 10 SDK gereklidir.' }
    & $taskPython release_notices.py $taskPublish $taskPackages
    if ($LASTEXITCODE -ne 0) { throw 'NuGet lisans bildirimleri paketlenemedi.' }
    $taskEngine = Join-Path $taskPublish 'engine'
    New-Item -ItemType Directory -Path $taskEngine -Force | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $taskStage 'engine\Artakalan.Engine') | Copy-Item -Destination $taskEngine -Recurse -Force
    foreach ($taskNotice in @('README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md')) {
        Copy-Item -LiteralPath (Join-Path $taskRoot $taskNotice) -Destination $taskPublish
    }
    $taskLegal = Join-Path $taskPublish 'licenses'
    foreach ($taskNotice in @('Microsoft-.NET-Library-License.txt', 'Microsoft-Windows-SDK-License.md', 'MPL-2.0.txt')) {
        Copy-Item -LiteralPath (Join-Path (Join-Path $taskRoot 'licenses') $taskNotice) -Destination $taskLegal
    }
    Copy-Item -LiteralPath (Join-Path $taskRoot 'Desktop\Assets\Artakalan.ico') -Destination $taskPublish
    New-Item -ItemType Directory -Path $taskDist -Force | Out-Null
    New-Item -ItemType Directory -Path $taskOutput | Out-Null
    Get-ChildItem -LiteralPath $taskPublish | Copy-Item -Destination $taskOutput -Recurse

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
    $taskTempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($taskResolvedStage.StartsWith($taskTempRoot, [StringComparison]::OrdinalIgnoreCase) -and ([IO.Path]::GetFileName($taskResolvedStage) -match '^ArtakalanBuild-[0-9a-f]{32}$')) {
        Remove-Item -LiteralPath $taskResolvedStage -Recurse
    }
}
