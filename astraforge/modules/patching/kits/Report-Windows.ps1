# SPDX-License-Identifier: AGPL-3.0-only
# Tells AstraForge which updates this machine is missing. It only reads and never installs anything.
#
#   .\Report-Windows.ps1 -Address https://astraforge.example.com/hooks/patching/ID -KeyFile C:\ProgramData\AstraForge\report-key.txt
#   .\Report-Windows.ps1 -File report.json
#   .\Report-Windows.ps1 -Address ... -KeyFile ... -Daily 07:30      also runs it every day at that time, as the system account
#
# The key file holds the key that AstraForge showed once. Let only administrators and the system read it.
[CmdletBinding()]
param([string]$Address = '', [string]$KeyFile = '', [string]$File = '', [string]$Daily = '')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2
if (-not $File -and -not ($Address -and $KeyFile)) { throw 'Give -Address and -KeyFile, or -File.' }
if ($Address -and $Address -notmatch '^https://') { throw 'The address has to start with https://' }

function Get-Report {
    $os = Get-CimInstance Win32_OperatingSystem
    $server = $os.ProductType -ne 1
    $version = if ($server) { if ($os.Caption -match 'Server (\d{4}( R2)?)') { ($Matches[1] -replace ' ', '-').ToLower() } else { '' } }
    else { $shown = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').DisplayVersion; $main = if ([int]$os.BuildNumber -ge 22000) { '11' } else { '10' }; "$main-$shown".ToLower() }
    $updates = @(); $restart = Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'
    $search = (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher()
    foreach ($u in $search.Search("IsInstalled=0 and IsHidden=0 and Type='Software'").Updates) {
        $kb = @($u.KBArticleIDs | ForEach-Object { "KB$_" }) -join ' '
        $security = [bool](@($u.Categories | Where-Object { $_.Name -match 'Security|Critical|Definition' }).Count) -or [bool]$u.MsrcSeverity
        $updates += @{ name = [string]$u.Title; now = 'missing'; to = $(if ($kb) { $kb } else { 'available' }); security = $security }
    }
    $software = @()
    foreach ($key in Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Microsoft SQL Server' -ErrorAction SilentlyContinue) {
        $setup = Get-ItemProperty (Join-Path $key.PSPath 'Setup') -ErrorAction SilentlyContinue
        if ($setup -and $setup.PSObject.Properties['Version']) { $software += @{ product = 'mssqlserver'; version = [string]$setup.Version } }
    }
    foreach ($s in Get-CimInstance Win32_Service | Where-Object { $_.Name -match '^postgresql' -and $_.PathName -match '\\PostgreSQL\\(\d+)' }) { if ($s.PathName -match '\\PostgreSQL\\(\d+)') { $software += @{ product = 'postgresql'; version = $Matches[1] } } }
    @{ system = $(if ($server) { 'windows-server' } else { 'windows' }); version = $version; label = [string]$os.Caption; restart = [bool]$restart; software = @($software); updates = @($updates) } | ConvertTo-Json -Depth 5 -Compress
}

if ($Daily) {
    if ($Daily -notmatch '^([01]\d|2[0-3]):[0-5]\d$') { throw 'Daily is a time such as 07:30.' }
    $call = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Address `"$Address`" -KeyFile `"$KeyFile`""
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $call
    Register-ScheduledTask -TaskName 'AstraForge update report' -Action $action -Trigger (New-ScheduledTaskTrigger -Daily -At $Daily) -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
    Write-Host "It runs every day at $Daily."
}
$report = Get-Report
if ($File) { [IO.File]::WriteAllText((Join-Path (Get-Location) $File), $report); Write-Host "The report is in $File."; return }
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$key = (Get-Content -LiteralPath $KeyFile -Raw).Trim()
Invoke-RestMethod -Method Post -Uri $Address -Headers @{ 'X-AstraForge-Key' = $key } -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes($report)) -TimeoutSec 60 | Out-Null
Write-Host 'The report was sent.'
