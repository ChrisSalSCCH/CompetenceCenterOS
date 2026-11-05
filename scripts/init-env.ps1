# Creates .env from .env.example and fills JWT_SECRET and POSTGRES_PASSWORD with random values.
# Usage (from any folder): powershell -ExecutionPolicy Bypass -File scripts\init-env.ps1
# An existing .env is never overwritten.
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (Test-Path '.env') {
  Write-Error '.env already exists - nothing changed. Delete it first if you want a fresh one.'
  exit 1
}

function New-RandomHex([int]$bytes) {
  $buffer = New-Object byte[] $bytes
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $rng.GetBytes($buffer)
  $rng.Dispose()
  return ([System.BitConverter]::ToString($buffer) -replace '-', '').ToLower()
}

$jwt = New-RandomHex 32
$db = New-RandomHex 16

$lines = Get-Content '.env.example' | ForEach-Object {
  if ($_ -match '^JWT_SECRET=') { "JWT_SECRET=$jwt" }
  elseif ($_ -match '^POSTGRES_PASSWORD=') { "POSTGRES_PASSWORD=$db" }
  elseif ($_ -match '^# DATABASE_URL=') { "DATABASE_URL=postgresql://circleos:${db}@localhost:5432/circleos" }
  else { $_ }
}
# UTF-8 without BOM, so docker compose reads the first variable correctly.
[System.IO.File]::WriteAllLines((Join-Path $root '.env'), $lines, (New-Object System.Text.UTF8Encoding($false)))

Write-Host '.env created with random JWT_SECRET and POSTGRES_PASSWORD.'
Write-Host 'Next: docker compose up --build -d'
