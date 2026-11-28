$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'Este ensaio cria uma conta descartável e exige o executor Windows hospedado do GitHub.'
}
$area = [IO.Path]::GetFullPath($env:RUNNER_TEMP)
$dist = Join-Path $area 'distribuicao'
$perfil = Join-Path $area 'Perfil isolado'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
& $python -X utf8 -B (Join-Path $dist 'instalacao.py') instalar --raiz $perfil --python $python
if ($LASTEXITCODE) { throw 'Falha na instalação isolada' }
$fonte = Join-Path $perfil 'Ponte/Fonte'
$credencial = Join-Path $fonte '.private/credencial.dpapi'
function Aleatorio { [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)) }
$cred = @{site='https://ensaio-identidade.chatgpt.site'; agent=(Aleatorio); dispatch=(Aleatorio)}
($cred | ConvertTo-Json -Compress) | node (Join-Path $fonte 'agente/configurar-credencial.mjs') | Out-Null
if ($LASTEXITCODE) { throw 'Falha ao proteger a credencial no primeiro perfil' }
$reaberta = (& powershell.exe -NoProfile -NonInteractive -File (Join-Path $fonte 'agente/ler-credencial.ps1') | ConvertFrom-Json)
if ($LASTEXITCODE -or $reaberta.agent -cne $cred.agent -or $reaberta.dispatch -cne $cred.dispatch) {throw 'Leitura da credencial do titular divergiu'}
$arquivoSelado = [IO.File]::ReadAllBytes($credencial)
foreach ($v in @($cred.agent,$cred.dispatch)) {
    if ([Text.Encoding]::Unicode.GetString($arquivoSelado).Contains($v) -or [Text.Encoding]::UTF8.GetString($arquivoSelado).Contains($v)) {throw 'Valor em claro no arquivo selado'}
}
$usuario = 'ExHom' + [Guid]::NewGuid().ToString('N').Substring(0,10)
$senha = ConvertTo-SecureString ('aB7!'+(Aleatorio)) -AsPlainText -Force
$conta = New-LocalUser -Name $usuario -Password $senha -Description 'Fixture efêmera da Fase 04'
$outra = [pscredential]::new(($env:COMPUTERNAME+'\'+$usuario),$senha)
$publica = Join-Path $env:PUBLIC ('Ensaio-Exempla-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $publica | Out-Null
$arquivoComum = Join-Path $publica 'credencial.dpapi'
Copy-Item -LiteralPath $credencial -Destination $arquivoComum
icacls.exe $publica /grant ('*'+$conta.SID.Value+':(OI)(CI)M') | Out-Null
if ($LASTEXITCODE) { throw 'Falha na permissão do arquivo público de ensaio' }
$scriptB = Join-Path $publica 'conferir.ps1'
@'
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security
$local=Join-Path $PSScriptRoot 'credencial.dpapi'
$bytes=[IO.File]::ReadAllBytes($local)
$scope=[Security.Cryptography.DataProtectionScope]::CurrentUser
try { [void][Security.Cryptography.ProtectedData]::Unprotect($bytes,$null,$scope); exit 4 }
catch [Security.Cryptography.CryptographicException] { $recusou=$true }
$seu=[Guid]::NewGuid().ToByteArray()
$selado=[Security.Cryptography.ProtectedData]::Protect($seu,$null,$scope)
$claro=[Security.Cryptography.ProtectedData]::Unprotect($selado,$null,$scope)
if (-not $recusou -or [Convert]::ToBase64String($claro) -ne [Convert]::ToBase64String($seu)) {exit 5}
@{recusou=$true;leu_proprio=$true;sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value} | ConvertTo-Json | Set-Content (Join-Path $PSScriptRoot 'resultado.json')
'@ | Set-Content -LiteralPath $scriptB -Encoding utf8
$windowsPowerShell=Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$helper=Start-Process -FilePath $windowsPowerShell -Credential $outra -LoadUserProfile -WindowStyle Hidden -WorkingDirectory $publica -ArgumentList @('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',('"'+$scriptB+'"')) -PassThru -Wait
if ($helper.ExitCode) {throw "Segunda identidade falhou, código $($helper.ExitCode)"}
$res=Get-Content -Raw -LiteralPath (Join-Path $publica 'resultado.json') | ConvertFrom-Json
if (-not $res.recusou -or -not $res.leu_proprio -or $res.sid -ne $conta.SID.Value -or $res.sid -eq [Security.Principal.WindowsIdentity]::GetCurrent().User.Value) {throw 'A prova cruzada não foi confirmada'}
$virtualizacao=@{hipervisor_presente=(Get-CimInstance Win32_ComputerSystem).HypervisorPresent;hyper_v_host=[bool](Get-Command Get-VMHost -ErrorAction SilentlyContinue);extensoes_monitor=(Get-CimInstance Win32_Processor | Select-Object -First 1).VMMonitorModeExtensions}
$prova=@{zip_sha256=$env:SHA_CANDIDATA;manifesto_sha256=(Get-FileHash -LiteralPath (Join-Path $dist 'MANIFESTO_PROGRAMA.json')).Hash.ToLowerInvariant();windows=(Get-CimInstance Win32_OperatingSystem).Caption;identidades_distintas=$true;credencial_do_primeiro_lida=$true;segundo_leu_arquivo_cifrado=$true;segundo_recusou_credencial_do_primeiro=$res.recusou;segundo_reabriu_credencial_propria=$res.leu_proprio;segredos_no_arquivo=$false;virtualizacao=$virtualizacao}
$prova | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $area 'prova-identidades.json') -Encoding utf8
Write-Output 'O segundo usuário abriu o arquivo, não conseguiu descriptografá-lo e conseguiu descriptografar sua própria amostra.'
