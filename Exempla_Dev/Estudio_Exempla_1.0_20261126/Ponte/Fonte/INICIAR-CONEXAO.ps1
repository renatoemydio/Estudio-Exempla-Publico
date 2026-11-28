$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$credential = Join-Path $root '.private\credencial.dpapi'
if (-not (Test-Path -LiteralPath $credential)) { throw 'A conexão ainda não está configurada.' }
$project = if ($env:ESTUDIO_EXEMPLA_RAIZ) { $env:ESTUDIO_EXEMPLA_RAIZ } else { [IO.Path]::GetFullPath((Join-Path $root '..\..')) }
if (Test-Path -LiteralPath (Join-Path $project '.instalacao\pendente.json')) { throw 'Recupere a instalação pendente antes de iniciar a ponte.' }
$env:ESTUDIO_EXEMPLA_RAIZ = $project
$profilePath = Join-Path $project 'perfil_estudio.json'
$profileNode = if (Test-Path -LiteralPath $profilePath) { (Get-Content -Raw -LiteralPath $profilePath | ConvertFrom-Json).node }
$nodeRecord = Join-Path $project '99_Teste_Estudio\Estudio_Exempla_v0.54\node-executavel.txt'
$recordedNode = if (Test-Path -LiteralPath $nodeRecord) { (Get-Content -LiteralPath $nodeRecord -Raw).Trim() }
$availableNode = (Get-Command node.exe -ErrorAction SilentlyContinue).Source
$node = @($profileNode, $recordedNode, $availableNode, (Join-Path $env:ProgramFiles 'nodejs\node.exe')) |
    Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
if (-not $node) { throw 'O Node do Estúdio não foi localizado. Confira node-executavel.txt.' }
$script = Join-Path $root 'agente\supervisionar.mjs'
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ') + '-' + $PID
$out = Join-Path $root ('.private\agente-saida-' + $stamp + '.log')
$err = Join-Path $root ('.private\agente-erros-' + $stamp + '.log')
$proc = Start-Process -FilePath $node -ArgumentList @('"' + $script + '"') -WorkingDirectory $root -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden -PassThru
Write-Output ('Conexão acionada; processo ' + $proc.Id + '. Confira o sinal no Painel de operação.')
