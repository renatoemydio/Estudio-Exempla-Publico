$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $root '.private\credencial.dpapi'))) { throw 'Conexão não configurada.' }
if (Test-Path -LiteralPath (Join-Path $root '.private\inventario-agent.lock')) { throw 'Inventário já ativo ou bloqueio a conferir.' }
$node = (Get-Command node.exe -ErrorAction Stop).Source
$script = Join-Path $root 'agente\inventory-agent.mjs'
$out = Join-Path $root '.private\inventario-saida.log'
$err = Join-Path $root '.private\inventario-erros.log'
$proc = Start-Process -FilePath $node -ArgumentList @('"' + $script + '"') -WorkingDirectory $root -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden -PassThru
Write-Output ('Executor de inventário iniciado; processo ' + $proc.Id + '.')
