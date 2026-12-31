# Installs on a test machine, updates, makes a backup and restores it.
$ErrorActionPreference = 'Stop'
if ($env:CI -ne 'true') { throw 'Only for a test machine.' }
$postgres = Get-Service 'postgresql*' | Select-Object -First 1
$bin = $env:PGBIN
$env:Path = "$bin;$env:Path"
Set-Service $postgres.Name -StartupType Manual
Start-Service $postgres.Name
$env:ASTRAFORGE_POSTGRES_ADMIN = "host=127.0.0.1 user=$env:PGUSER password=$env:PGPASSWORD dbname=postgres"
$config = Join-Path $env:ProgramData 'AstraForge'
$exe = Join-Path $env:ProgramFiles 'AstraForge\venv\Scripts\python.exe'
$app = Join-Path $env:ProgramFiles 'AstraForge\app'

function Wait-Ready {
  foreach ($n in 1..40) {
    try { if ((Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8080/health/ready).StatusCode -eq 200) { Write-Host 'Ready'; return } } catch { Start-Sleep 1 }
  }
  Get-Content (Join-Path $config 'logs\astraforge.log') -ErrorAction SilentlyContinue
  Get-ScheduledTaskInfo -TaskName 'AstraForge Convergence'
  throw 'AstraForge did not start.'
}
function Invoke-AstraForge {
  Push-Location $app
  try { & $exe -B -m astraforge --config $config @args; if ($LASTEXITCODE -ne 0) { throw "astraforge $args failed." } } finally { Pop-Location }
}
.\deploy\windows\Install-AstraForge.ps1 -Url https://astraforge.example.com -Python python
Wait-Ready
if (-not (Select-String -Path (Join-Path $config 'logs\astraforge.log') -Pattern '/#setup' -Quiet)) { throw 'No setup code.' }
icacls (Join-Path $config 'owner.env')
if ((icacls (Join-Path $config 'owner.env')) -match 'LOCAL SERVICE') { throw 'The app can read the owner file.' }
.\deploy\windows\Install-AstraForge.ps1 -Python python   # the same command updates
Wait-Ready
Invoke-AstraForge server check
$dump = Join-Path $config 'backups\one.dump'
Invoke-AstraForge backup $dump
Stop-ScheduledTask -TaskName 'AstraForge Convergence'
Start-Sleep 2
& "$bin\psql.exe" -h 127.0.0.1 -d astraforge -c 'DROP SCHEMA public CASCADE' -c 'CREATE SCHEMA public AUTHORIZATION pg_database_owner'
if ($LASTEXITCODE -ne 0) { throw 'psql failed.' }
Invoke-AstraForge restore $dump
Start-ScheduledTask -TaskName 'AstraForge Convergence'
Wait-Ready
