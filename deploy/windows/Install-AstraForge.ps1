<#
Installs or updates AstraForge on one Windows Server. Run in an elevated PowerShell from the AstraForge folder:
  $env:ASTRAFORGE_POSTGRES_ADMIN = 'host=127.0.0.1 user=postgres password=...'
  .\deploy\windows\Install-AstraForge.ps1 -Url https://astraforge.example.com
#>
[CmdletBinding()]
param(
  [string]$Url,
  [string]$Python = 'py',
  [string]$Folder = (Join-Path $env:ProgramFiles 'AstraForge'),
  [string]$Config = (Join-Path $env:ProgramData 'AstraForge')
)
$ErrorActionPreference = 'Stop'
$task = 'AstraForge Convergence'
$service = '*S-1-5-19'   # Local Service, by number because its name differs by language
$admins = '*S-1-5-32-544'
$system = '*S-1-5-18'

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
  & $Program @Arguments
  if ($LASTEXITCODE -ne 0) { throw "$Program stopped with code $LASTEXITCODE." }
}
$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this in an elevated PowerShell.' }
$source = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$venv = Join-Path $Folder 'venv'
$app = Join-Path $Folder 'app'
$exe = Join-Path $venv 'Scripts\python.exe'

New-Item -ItemType Directory -Force $Folder, $Config | Out-Null
Invoke-Checked 'icacls' @($Config, '/inheritance:r', '/grant:r', "${admins}:(OI)(CI)F", "${system}:(OI)(CI)F", "${service}:(RX)", '/Q')
if (-not (Test-Path $exe)) { Invoke-Checked $Python @('-m', 'venv', $venv) }
Invoke-Checked $exe @('-c', 'import sys; sys.exit(sys.version_info < (3, 11))')
Invoke-Checked $exe @('-m', 'pip', 'install', '--quiet', '--require-hashes', '-r', (Join-Path $source 'requirements-server.txt'))

$update = Test-Path (Join-Path $Config 'astraforge.env')
if ($update -and (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue)) { Stop-ScheduledTask -TaskName $task }
$new = "$app.new"
if (Test-Path $new) { Remove-Item -Recurse -Force $new }
robocopy $source $new /E /XD .git __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'The files could not be copied.' }

$env:ASTRAFORGE_DATA = Join-Path $Config 'data'
$logs = Join-Path $Config 'logs'
New-Item -ItemType Directory -Force $env:ASTRAFORGE_DATA, $logs | Out-Null
Push-Location $new
try {
  if ($update) {
    $backups = Join-Path $Config 'backups'
    New-Item -ItemType Directory -Force $backups | Out-Null
    Invoke-Checked $exe @('-m', 'astraforge', '--config', $Config, 'backup', (Join-Path $backups ("before-update-{0:yyyyMMdd-HHmmss}.dump" -f (Get-Date))))
    Invoke-Checked $exe @('-m', 'astraforge', '--config', $Config, 'server', 'update')
  } else {
    if (-not $Url) { throw 'Give the address people will open: -Url https://astraforge.example.com' }
    Invoke-Checked $exe @('-m', 'astraforge', '--config', $Config, 'server', 'init', '--url', $Url)
    Add-Content -Path (Join-Path $Config 'astraforge.env') -Value "ASTRAFORGE_DATA=$env:ASTRAFORGE_DATA" -Encoding ascii
  }
} finally { Pop-Location }
# The running app may read its settings and the key file. Only administrators may read the owner file.
foreach ($file in 'astraforge.env', 'keys.json') { Invoke-Checked 'icacls' @((Join-Path $Config $file), '/grant:r', "${service}:(R)", '/Q') }
foreach ($dir in $env:ASTRAFORGE_DATA, $logs) { Invoke-Checked 'icacls' @($dir, '/grant:r', "${service}:(OI)(CI)M", '/Q') }

if (Test-Path "$app.old") { Remove-Item -Recurse -Force "$app.old" }
if (Test-Path $app) { Move-Item $app "$app.old" }
Move-Item $new $app

$log = Join-Path $logs 'astraforge.log'
$run = "/d /c `"`"$exe`" -B -u -m astraforge --config `"$Config`" >> `"$log`" 2>&1`""
$action = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\cmd.exe') -Argument $run -WorkingDirectory $app
$options = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$who = New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount
Register-ScheduledTask -TaskName $task -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) -Settings $options -Principal $who -Force | Out-Null
Start-ScheduledTask -TaskName $task
Write-Host "AstraForge runs on 127.0.0.1:8080. Put your TLS proxy in front of it. The first setup code is in $log"
