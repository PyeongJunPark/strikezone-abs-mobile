param(
    [string]$PhoneHost,
    [ValidateRange(1, 65535)][int]$PhonePort = 9999,
    [ValidateRange(1, 65535)][int]$WebPort = 8785,
    [string]$Device = 'cpu',
    [string]$PythonPath,
    [string]$FFmpegPath,
    [string]$PoseModel = 'models/pose.pt',
    [string]$BallModel = 'models/ball.pt'
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    # Use interface types so renamed and localized Wi-Fi adapters work too.
    $addresses = foreach ($nic in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
        if ($nic.OperationalStatus -ne 'Up') { continue }
        if (-not $PhoneHost -and $nic.NetworkInterfaceType -ne 'Wireless80211') { continue }
        foreach ($ip in $nic.GetIPProperties().UnicastAddresses) {
            if ($ip.Address.AddressFamily -eq 'InterNetwork' -and
                $ip.DuplicateAddressDetectionState -eq 'Preferred' -and
                $ip.Address.IPAddressToString -notlike '169.254.*') {
                $ip.Address.IPAddressToString
            }
        }
    }
    if (-not $PhoneHost) {
        if (@($addresses).Count -ne 1) { throw 'Connect to Wi-Fi or specify one local IPv4 address with -PhoneHost.' }
        $PhoneHost = $addresses
    }
    if ($PhoneHost -notin $addresses) { throw 'Use one active local IPv4 address for -PhoneHost.' }

    $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    if ($listeners | Where-Object { $_.Port -eq $PhonePort -and $_.Address.IPAddressToString -in $PhoneHost,'0.0.0.0','::' }) {
        throw "Phone port $PhonePort is busy. Close test_dump_receiver.py if running, or set -PhonePort."
    }
    if ($listeners | Where-Object { $_.Port -eq $WebPort -and $_.Address.IPAddressToString -in '127.0.0.1','0.0.0.0','::' }) {
        throw "Web port $WebPort is busy. Close the previous web server or set -WebPort."
    }

    if (-not $PythonPath) {
        $PythonPath = '.venv/Scripts/python.exe'
        if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
            $PythonPath = (Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
        }
    }
    if (-not $FFmpegPath) {
        $FFmpegPath = (Get-Command ffmpeg.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
        if (-not $FFmpegPath) {
            $FFmpegPath = (Get-ChildItem -LiteralPath 'outputs/phone-runtime/imageio_ffmpeg/binaries' -Filter 'ffmpeg*.exe' -File -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
        }
    }
    if (-not $PythonPath -or -not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) { throw 'Specify python.exe with -PythonPath.' }
    if (-not $FFmpegPath -or -not (Test-Path -LiteralPath $FFmpegPath -PathType Leaf)) { throw 'Specify ffmpeg.exe with -FFmpegPath.' }
    foreach ($model in $PoseModel, $BallModel) {
        if (-not (Test-Path -LiteralPath $model -PathType Leaf)) { throw "Missing model: $model. See docs/local-judgment-web.md." }
    }

    Write-Host "Android: ${PhoneHost}:$PhonePort"
    Write-Host "Web: http://127.0.0.1:$WebPort/"
    & $PythonPath -X utf8 -u server/scripts/serve_judgment.py --phone-host $PhoneHost --phone-port $PhonePort `
        --pose-model $PoseModel --ball-model $BallModel --ffmpeg $FFmpegPath --port $WebPort --device $Device
    if ($LASTEXITCODE -ne 0) { throw "Judgment server exited with code $LASTEXITCODE." }
} finally {
    Pop-Location
}
