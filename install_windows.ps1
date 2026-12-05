param(
    [string]$Dest = $(if ($env:CONVEYOR_DEST) { $env:CONVEYOR_DEST } else { Join-Path $env:USERPROFILE "esp32-smart-conveyor" }),
    [string]$Repo = "https://github.com/ChepuriNatraj/esp32-smart-conveyor.git",
    [string]$Branch = "main",
    [switch]$NoSetup,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = $machine + ";" + $user
}

function Find-Command($name) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Install-WithWinget($id, $label) {
    if (-not (Find-Command "winget")) {
        throw "winget is missing. Install '$label' by hand (or 'App Installer' from the Microsoft Store) and run this again."
    }
    Write-Host "Installing $label..." -ForegroundColor Cyan
    & winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements
    Update-SessionPath
}

function Find-VsCode {
    $cmd = Find-Command "code"
    if ($cmd) { return $cmd }
    foreach ($path in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Microsoft VS Code\bin\code.cmd"),
        "C:\Program Files\Microsoft VS Code\bin\code.cmd"
    )) {
        if (Test-Path $path) { return $path }
    }
    return $null
}

Write-Host "Smart Conveyor installer" -ForegroundColor Cyan

if (-not (Find-Command "git")) { Install-WithWinget "Git.Git" "Git" }
if (-not (Find-Command "git")) { throw "Git was installed but is not on PATH yet. Open a new terminal and run this again." }

if (Test-Path (Join-Path $Dest ".git")) {
    Write-Host "Project already cloned at $Dest, updating it."
    & git -C $Dest fetch origin
    $dirty = (& git -C $Dest status --porcelain | Out-String).Trim()
    if ($dirty) {
        $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
        Write-Host "Local changes found. Saving them with git stash (restore later with: git stash pop)." -ForegroundColor Yellow
        & git -C $Dest stash push -u -m "installer-auto-stash-$stamp"
    }
    & git -C $Dest checkout $Branch
    & git -C $Dest pull --ff-only origin $Branch
    if ($LASTEXITCODE -ne 0) {
        throw "Could not update $Dest. Run 'git -C $Dest status' to see why, or delete the folder and run this again."
    }
} elseif (Test-Path $Dest) {
    throw "$Dest exists and is not a git clone. Pass -Dest with another folder."
} else {
    Write-Host "Cloning $Repo into $Dest"
    & git clone --branch $Branch $Repo $Dest
}

$setupScript = Join-Path $Dest "setup_windows.ps1"
$setupOk = $true
if (-not $NoSetup) {
    if (-not (Test-Path $setupScript)) { throw "setup_windows.ps1 is not in the clone. Is the branch '$Branch' up to date on GitHub?" }
    Write-Host "Running the dependency setup (an administrator window will ask for permission)..." -ForegroundColor Cyan
    $argList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$setupScript`"")
    if ($CheckOnly) { $argList += "-CheckOnly" }
    $proc = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList $argList
    $setupOk = $proc.ExitCode -eq 0
    if (-not $setupOk) { Write-Host "Setup reported items that need attention. Read its table, then re-run .\setup_windows.bat." -ForegroundColor Yellow }
}

$code = Find-VsCode
if (-not $code) {
    Install-WithWinget "Microsoft.VisualStudioCode" "Visual Studio Code"
    $code = Find-VsCode
}
if ($code) {
    Write-Host "Opening VS Code with the project and the README." -ForegroundColor Cyan
    & $code $Dest (Join-Path $Dest "README.md")
} else {
    Write-Host "VS Code could not be found. Open the folder $Dest by hand." -ForegroundColor Yellow
}

if ($setupOk) { exit 0 } else { exit 1 }
