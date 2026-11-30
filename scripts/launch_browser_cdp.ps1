# Launch Microsoft Edge (or Chrome) with remote debugging port 9222.
# Log into your Enquiries portal in this window, then start the Enquiry Agent popup.
param(
    [string]$Url = "http://127.0.0.1:8010/",
    [int]$Port = 9222
)

$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if (-not (Test-Path $edge)) {
    $edge = "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
}
if (-not (Test-Path $edge)) {
    $edge = "C:\Program Files\Google\Chrome\Application\chrome.exe"
}

$profileDir = Join-Path $PSScriptRoot "..\data\cdp_browser_profile"
New-Item -ItemType Directory -Force -Path $profileDir | Out-Null

Write-Host "Starting browser with CDP debugging on port $Port..."
Start-Process -FilePath $edge -ArgumentList @(
    "--remote-debugging-port=$Port",
    "--user-data-dir=$profileDir",
    $Url
)
