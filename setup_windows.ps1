param(
    [switch]$CheckOnly,
    [switch]$SkipArduino,
    [switch]$SkipBroker,
    [switch]$SkipCompile,
    [switch]$NoPrompt
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $ProjectRoot "backend"
$FirmwareDir = Join-Path $ProjectRoot "firmware\conveyor_esp32"
$EnvFile = Join-Path $ProjectRoot ".env"
$EnvExample = Join-Path $ProjectRoot ".env.example"
$MosquittoDir = "C:\Program Files\mosquitto"
$Esp32Url = "https://espressif.github.io/arduino-esp32/package_esp32_index.json"
$Libraries = @("PubSubClient", "ArduinoJson", "DHT sensor library", "Adafruit Unified Sensor", "Adafruit GFX Library", "Adafruit SSD1306")
$Results = New-Object System.Collections.ArrayList

function Add-Result($name, $ok, $detail) {
    [void]$Results.Add([pscustomobject]@{ Item = $name; Status = $(if ($ok) { "OK" } else { "MISSING" }); Detail = $detail })
    $colour = if ($ok) { "Green" } else { "Yellow" }
    Write-Host ("[{0}] {1} {2}" -f $(if ($ok) { "ok" } else { "--" }), $name, $detail) -ForegroundColor $colour
}

function Write-Step($text) {
    Write-Host ""
    Write-Host "== $text" -ForegroundColor Cyan
}

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($id)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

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

function Get-PythonCommand {
    foreach ($candidate in @("py", "python", "python3")) {
        $path = Find-Command $candidate
        if (-not $path) { continue }
        if ($path -like "*WindowsApps*") { continue }
        try {
            $versionArgs = if ($candidate -eq "py") { @("-3", "--version") } else { @("--version") }
            $text = (& $path @versionArgs 2>&1 | Out-String).Trim()
            if ($text -match "Python (\d+)\.(\d+)") {
                if ([int]$Matches[1] -gt 3 -or ([int]$Matches[1] -eq 3 -and [int]$Matches[2] -ge 10)) {
                    return [pscustomobject]@{ Path = $path; Prefix = $(if ($candidate -eq "py") { @("-3") } else { @() }); Version = $text }
                }
            }
        } catch { }
    }
    return $null
}

function Install-WithWinget($id, $label) {
    if ($CheckOnly) { return $false }
    if (-not (Find-Command "winget")) {
        Write-Host "winget is not available. Install '$label' by hand, then run this script again." -ForegroundColor Red
        return $false
    }
    Write-Host "Installing $label with winget..."
    & winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements
    Update-SessionPath
    return $true
}

function Get-MosquittoVersion {
    $exe = Join-Path $MosquittoDir "mosquitto.exe"
    if (-not (Test-Path $exe)) { return $null }
    try {
        $text = (& $exe -h 2>&1 | Out-String)
        if ($text -match "mosquitto version ([\d\.]+)") { return $Matches[1] }
    } catch { }
    return "installed"
}

function Get-ArduinoLibVersions {
    $cli = Find-Command "arduino-cli"
    if (-not $cli) { return @{} }
    $json = & $cli lib list --format json 2>$null | Out-String
    $map = @{}
    if (-not $json.Trim()) { return $map }
    $data = $json | ConvertFrom-Json
    $items = if ($data.installed_libraries) { $data.installed_libraries } else { $data }
    foreach ($item in $items) {
        $lib = if ($item.library) { $item.library } else { $item }
        if ($lib.name) { $map[$lib.name] = $lib.version }
    }
    return $map
}

function Read-Secret($prompt) {
    $secure = Read-Host -Prompt $prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

function Set-EnvValue($lines, $key, $value) {
    $found = $false
    $out = foreach ($line in $lines) {
        if ($line -match "^\s*$key\s*=") { $found = $true; "$key=$value" } else { $line }
    }
    if (-not $found) { $out = @($out) + "$key=$value" }
    return $out
}

$needsAdmin = (-not $CheckOnly) -and (-not $SkipBroker)
if ($needsAdmin -and -not (Test-Admin)) {
    Write-Host "Administrator rights are needed for the broker and firewall rules. Re-launching elevated..." -ForegroundColor Yellow
    $argList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$($MyInvocation.MyCommand.Path)`"")
    foreach ($name in @("CheckOnly", "SkipArduino", "SkipBroker", "SkipCompile", "NoPrompt")) {
        if ((Get-Variable $name).Value) { $argList += "-$name" }
    }
    Start-Process powershell -Verb RunAs -ArgumentList $argList
    exit 0
}

Write-Host "Smart Conveyor setup for Windows" -ForegroundColor Cyan
Write-Host "Project folder: $ProjectRoot"
if ($CheckOnly) { Write-Host "Check-only mode: nothing will be installed or changed." -ForegroundColor Yellow }

Write-Step "1. Windows package manager"
$hasWinget = [bool](Find-Command "winget")
Add-Result "winget" $hasWinget $(if ($hasWinget) { "" } else { "install 'App Installer' from the Microsoft Store" })

Write-Step "2. Python 3.10 or newer"
$py = Get-PythonCommand
if (-not $py) {
    if (Install-WithWinget "Python.Python.3.12" "Python 3.12") { $py = Get-PythonCommand }
}
Add-Result "Python" ([bool]$py) $(if ($py) { $py.Version } else { "not found (the Microsoft Store stub does not count)" })

Write-Step "3. Git"
$git = Find-Command "git"
if (-not $git) {
    if (Install-WithWinget "Git.Git" "Git") { $git = Find-Command "git" }
}
Add-Result "Git" ([bool]$git) $(if ($git) { (& git --version) } else { "not found" })

if (-not $SkipBroker) {
    Write-Step "4. Mosquitto MQTT broker"
    $mosq = Get-MosquittoVersion
    if (-not $mosq) {
        if (Install-WithWinget "EclipseFoundation.Mosquitto" "Eclipse Mosquitto") { $mosq = Get-MosquittoVersion }
    }
    Add-Result "Mosquitto" ([bool]$mosq) $(if ($mosq) { "version $mosq in $MosquittoDir" } else { "not found" })
    $service = Get-Service -Name "mosquitto" -ErrorAction SilentlyContinue
    Add-Result "Mosquitto service" ([bool]$service) $(if ($service) { "status $($service.Status)" } else { "not registered" })
}

if (-not $SkipArduino) {
    Write-Step "5. Arduino CLI, ESP32 core and libraries"
    $cli = Find-Command "arduino-cli"
    if (-not $cli) {
        if (Install-WithWinget "ArduinoSA.CLI" "Arduino CLI") { $cli = Find-Command "arduino-cli" }
    }
    Add-Result "arduino-cli" ([bool]$cli) $(if ($cli) { (& $cli version | Out-String).Trim() } else { "not found" })
    if ($cli) {
        if (-not $CheckOnly) {
            & $cli config init --overwrite 2>$null | Out-Null
            & $cli config add board_manager.additional_urls $Esp32Url 2>$null | Out-Null
            & $cli core update-index
        }
        $coreText = (& $cli core list 2>$null | Out-String)
        $coreOk = $false
        if ($coreText -match "esp32:esp32\s+(\d+)\.") { $coreOk = [int]$Matches[1] -ge 3 }
        if (-not $coreOk -and -not $CheckOnly) {
            & $cli core install esp32:esp32
            $coreText = (& $cli core list 2>$null | Out-String)
            if ($coreText -match "esp32:esp32\s+(\d+)\.") { $coreOk = [int]$Matches[1] -ge 3 }
        }
        $coreLine = ($coreText -split "`r?`n" | Where-Object { $_ -match "esp32:esp32" } | Select-Object -First 1)
        Add-Result "ESP32 core 3.x" $coreOk $(if ($coreLine) { $coreLine.Trim() } else { "not installed" })

        $versions = Get-ArduinoLibVersions
        foreach ($lib in $Libraries) {
            if (-not $versions.ContainsKey($lib) -and -not $CheckOnly) {
                & $cli lib install $lib
                $versions = Get-ArduinoLibVersions
            }
            $have = $versions.ContainsKey($lib)
            $detail = if ($have) { "version $($versions[$lib])" } else { "not installed" }
            if ($lib -eq "ArduinoJson" -and $have -and -not ([string]$versions[$lib]).StartsWith("7.")) {
                Add-Result "Library $lib" $false "version $($versions[$lib]) found, the sketch needs 7.x"
            } else {
                Add-Result "Library $lib" $have $detail
            }
        }
    }
}

Write-Step "6. Backend virtual environment"
if ($py) {
    $venvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $venvPython) -and -not $CheckOnly) {
        & $py.Path @($py.Prefix) -m venv (Join-Path $BackendDir ".venv")
    }
    if (Test-Path $venvPython) {
        if (-not $CheckOnly) {
            & $venvPython -m pip install --quiet --upgrade pip
            & $venvPython -m pip install --quiet -r (Join-Path $BackendDir "requirements.txt")
        }
        $flask = (& $venvPython -c "import flask, paho.mqtt; print('Flask ' + flask.__version__ if hasattr(flask,'__version__') else 'Flask')" 2>&1 | Out-String).Trim()
        $pyOk = $LASTEXITCODE -eq 0
        Add-Result "Backend packages" $pyOk $(if ($pyOk) { "$flask, paho-mqtt" } else { "Flask or paho-mqtt missing in backend\.venv" })
    } else {
        Add-Result "Backend packages" $false "backend\.venv not created"
    }
} else {
    Add-Result "Backend packages" $false "needs Python first"
}

if (-not $CheckOnly -and -not $SkipBroker -and (Get-MosquittoVersion)) {
    Write-Step "7. Broker configuration, .env and firewall"
    $envLines = @()
    if (Test-Path $EnvFile) {
        Write-Host ".env already exists, keeping it."
        $envLines = Get-Content $EnvFile
    } elseif (Test-Path $EnvExample) {
        $envLines = Get-Content $EnvExample
    }
    $brokerPassword = $null
    $passwdFile = Join-Path $MosquittoDir "conveyor_passwd"
    $configFile = Join-Path $MosquittoDir "mosquitto.conf"
    $configure = $true
    if (-not $NoPrompt -and (Test-Path $passwdFile)) {
        $answer = Read-Host "A broker password file already exists. Replace it and the broker config? (y/N)"
        $configure = $answer -match "^[yY]"
    }
    if ($configure -and -not $NoPrompt) {
        $brokerPassword = Read-Secret "Choose the MQTT password for user 'conveyor' (also goes into firmware config.h)"
    }
    if ($configure -and $brokerPassword) {
        if (Test-Path $configFile) {
            $backup = "$configFile.bak"
            if (-not (Test-Path $backup)) { Copy-Item $configFile $backup }
        }
        $conf = @(
            "listener 1883 0.0.0.0",
            "allow_anonymous false",
            "password_file $passwdFile",
            "persistence true",
            "max_queued_messages 200"
        )
        Set-Content -Path $configFile -Value $conf -Encoding ASCII
        & (Join-Path $MosquittoDir "mosquitto_passwd.exe") -b -c $passwdFile conveyor $brokerPassword
        $envLines = Set-EnvValue $envLines "MQTT_USER" "conveyor"
        $envLines = Set-EnvValue $envLines "MQTT_PASSWORD" $brokerPassword
        $envLines = Set-EnvValue $envLines "MQTT_HOST" "localhost"
    }
    if (-not $NoPrompt) {
        $pin = Read-Secret "Choose the dashboard control PIN (Enter to keep the current value)"
        if ($pin) { $envLines = Set-EnvValue $envLines "CONTROL_PIN" $pin }
        $key = Read-Secret "Paste your Gemini API key (Enter to skip, the AI advisor stays off)"
        if ($key) { $envLines = Set-EnvValue $envLines "GEMINI_API_KEY" $key }
    }
    if ($envLines.Count -gt 0) {
        Set-Content -Path $EnvFile -Value $envLines -Encoding ASCII
        Write-Host ".env written (it is git-ignored)."
    }
    $service = Get-Service -Name "mosquitto" -ErrorAction SilentlyContinue
    if ($service) {
        Set-Service -Name "mosquitto" -StartupType Automatic
        Restart-Service -Name "mosquitto"
    }
    foreach ($rule in @(@{ N = "Conveyor MQTT 1883"; P = 1883 }, @{ N = "Conveyor dashboard 5000"; P = 5000 })) {
        if (-not (Get-NetFirewallRule -DisplayName $rule.N -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName $rule.N -Direction Inbound -Protocol TCP -LocalPort $rule.P -Action Allow -Profile Private | Out-Null
        }
    }
}

Write-Step "8. Final verification"
if (-not $SkipBroker) {
    $service = Get-Service -Name "mosquitto" -ErrorAction SilentlyContinue
    $running = $service -and $service.Status -eq "Running"
    Add-Result "Broker running" ([bool]$running) $(if ($running) { "mosquitto service is running" } else { "start it with: net start mosquitto" })
    $tcp = $false
    try {
        $client = New-Object Net.Sockets.TcpClient
        $iar = $client.BeginConnect("127.0.0.1", 1883, $null, $null)
        $tcp = $iar.AsyncWaitHandle.WaitOne(1500) -and $client.Connected
        $client.Close()
    } catch { }
    Add-Result "Port 1883 answers" $tcp $(if ($tcp) { "" } else { "broker not listening" })
    $rules = (Get-NetFirewallRule -DisplayName "Conveyor MQTT 1883", "Conveyor dashboard 5000" -ErrorAction SilentlyContinue | Measure-Object).Count
    Add-Result "Firewall rules" ($rules -eq 2) "$rules of 2 present"
}
Add-Result ".env file" (Test-Path $EnvFile) $(if (Test-Path $EnvFile) { "present" } else { "missing, copy .env.example to .env" })

if ($py -and (Test-Path (Join-Path $BackendDir ".venv\Scripts\python.exe"))) {
    Push-Location $BackendDir
    try {
        $testOut = (& ".venv\Scripts\python.exe" -m unittest test_logic 2>&1 | Out-String)
        $testOk = $testOut -match "OK\s*$" -or $testOut -match "\nOK"
        $ran = if ($testOut -match "Ran (\d+) tests") { $Matches[1] } else { "?" }
        Add-Result "Backend unit tests" $testOk "$ran tests"
    } finally { Pop-Location }
}

if (-not $SkipArduino -and -not $SkipCompile) {
    $cli = Find-Command "arduino-cli"
    if ($cli -and (Test-Path $FirmwareDir)) {
        Write-Host "Compiling the firmware for ESP32 Dev Module (a few minutes the first time)..."
        $compileOut = (& $cli compile --fqbn esp32:esp32:esp32 $FirmwareDir 2>&1 | Out-String)
        $compileOk = $LASTEXITCODE -eq 0
        $detail = if ($compileOk) { "firmware compiles" } else { ($compileOut -split "`r?`n" | Where-Object { $_ -match "error" } | Select-Object -First 3) -join " | " }
        Add-Result "Firmware compile" $compileOk $detail
    }
}

$missing = @($Results | Where-Object { $_.Status -ne "OK" })
Write-Host ""
Write-Host "Summary" -ForegroundColor Cyan
$Results | Format-Table -AutoSize
if ($missing.Count -eq 0) {
    Write-Host "Everything is installed and verified." -ForegroundColor Green
} else {
    Write-Host ("{0} item(s) need attention (see MISSING rows above)." -f $missing.Count) -ForegroundColor Yellow
}

$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } | Select-Object -First 1).IPAddress
Write-Host ""
Write-Host "Next steps" -ForegroundColor Cyan
Write-Host "1. In firmware\conveyor_esp32\config.h set WIFI_SSID, WIFI_PASS, MQTT_HOST ($ip), MQTT_USER conveyor and your MQTT password."
Write-Host "2. Upload: arduino-cli upload -p COMx --fqbn esp32:esp32:esp32 firmware\conveyor_esp32"
Write-Host "3. Start the backend: backend\.venv\Scripts\python.exe backend\app.py   (or add --simulate to try it without hardware)"
Write-Host "4. Open http://localhost:5000 here, or http://${ip}:5000 from another device on the same Wi-Fi."

if (-not $NoPrompt) { [void](Read-Host "Press Enter to close") }
if ($missing.Count -gt 0) { exit 1 }
exit 0
