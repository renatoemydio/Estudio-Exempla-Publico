$ErrorActionPreference = 'Stop'
$payload = [Console]::In.ReadLine()
if ([string]::IsNullOrWhiteSpace($payload)) { throw 'Credencial vazia.' }
$null = $payload | ConvertFrom-Json
Add-Type -AssemblyName System.Security
$bytes = [Text.Encoding]::UTF8.GetBytes($payload)
$sealed = [Security.Cryptography.ProtectedData]::Protect($bytes, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
$folder = Join-Path (Split-Path $PSScriptRoot) '.private'
[IO.Directory]::CreateDirectory($folder) | Out-Null
$target = Join-Path $folder 'credencial.dpapi'
if (Test-Path -LiteralPath $target) { throw 'Credencial existente: não substituir automaticamente.' }
$stream = [IO.File]::Open($target, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
try { $stream.Write($sealed,0,$sealed.Length); $stream.Flush($true) } finally { $stream.Dispose() }
Write-Output 'Credencial protegida para este usuário do Windows.'
