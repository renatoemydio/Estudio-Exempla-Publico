$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$target = Join-Path (Join-Path (Split-Path $PSScriptRoot) '.private') 'credencial.dpapi'
$sealed = [IO.File]::ReadAllBytes($target)
$bytes = [Security.Cryptography.ProtectedData]::Unprotect($sealed, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Console]::Write([Text.Encoding]::UTF8.GetString($bytes))
