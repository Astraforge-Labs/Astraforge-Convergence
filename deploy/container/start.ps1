# Starts the server edition in containers, and sets it up the first time.
#   deploy\container\start.ps1                           on this computer only, at https://localhost
#   deploy\container\start.ps1 astraforge.example.com    for a team, at a name that leads to this server
param([string]$Name = '')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Stop-Here($text) { Write-Host "`n$text" -ForegroundColor Yellow; exit 1 }
function Invoke-Compose { docker compose @args; if ($LASTEXITCODE) { Stop-Here "This step did not work: docker compose $args" } }
function Write-Plain($file, $text) { [IO.File]::WriteAllText((Join-Path $PSScriptRoot $file), $text) }   # no mark at the start, which Docker would read as part of it

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Stop-Here 'Docker is not installed. Get Docker Desktop from https://docs.docker.com/get-docker/ and run this again.' }
$ErrorActionPreference = 'Continue'   # Windows PowerShell takes each line that Docker writes beside its answer for an error
docker info *> $null
if ($LASTEXITCODE) { Stop-Here 'Docker is installed, but it is not running. Start Docker Desktop, wait until it is ready, and run this again.' }

if (Test-Path .env) {
  $hostName = (@(Get-Content .env) -match '^ASTRAFORGE_HOST=' | Select-Object -First 1) -replace '^ASTRAFORGE_HOST=', ''
  if ($Name -and $Name -ne $hostName) { Stop-Here "This server is set up as $hostName. Its address is in deploy\container\.env and cannot be changed here." }
} else {
  $hostName = if ($Name) { $Name } else { 'localhost' }
  $text = "ASTRAFORGE_HOST=$hostName`n"
  if ($hostName -eq 'localhost') { $text += "ASTRAFORGE_ADDRESS=127.0.0.1`n" }   # nobody else can reach it
  Write-Plain '.env' $text
}
New-Item -ItemType Directory -Force secrets, backups | Out-Null
if (-not (Test-Path secrets/postgres_password)) {
  $bytes = New-Object byte[] 24
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  Write-Plain 'secrets/postgres_password' (($bytes | ForEach-Object { $_.ToString('x2') }) -join '')
}

Write-Host "`nBuilding AstraForge. The first time takes a few minutes."
Invoke-Compose build --quiet app
docker compose run --rm -T --entrypoint sh setup -c 'test -f /config/astraforge.env' *> $null
if ($LASTEXITCODE) {
  Write-Host "`nSetting up the database."
  Invoke-Compose run --rm -T setup
} elseif ("$(docker compose run --rm -T admin server check 2>&1)" -like '*older than this version*') {
  Write-Host "`nThis is a newer version. Saving a backup in deploy\container\backups, then updating the database."
  Invoke-Compose run --rm -T admin backup "/backups/before-update-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
  Invoke-Compose run --rm -T admin server update
}
Invoke-Compose up --detach --wait

Write-Host "`nAstraForge runs at https://$hostName" -ForegroundColor Green
if ($hostName -eq 'localhost') { Write-Host 'Your browser warns about the certificate, because it was made on this computer. Continue to the page.' }
$log = @(docker compose logs --no-log-prefix app 2>$null)
$at = -1
for ($i = 0; $i -lt $log.Count; $i++) { if ("$($log[$i])" -like '*/#setup*') { $at = $i } }
if ($at -ge 0 -and $at + 1 -lt $log.Count) { Write-Host "`nFirst time here? Open https://$hostName/#setup and enter this code: $($log[$at + 1])" }
Write-Host "`nStop it:  docker compose --project-directory deploy\container stop`nStart it: run this script again. Your data stays."
