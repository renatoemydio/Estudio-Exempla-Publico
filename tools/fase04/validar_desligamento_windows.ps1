param([switch]$DiscoDoSistema)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'O ensaio de desligamento exige o Windows descartável do GitHub.'
}
$variante = if ($DiscoDoSistema) { 'sistema' } else { 'volume' }
$fonte = Join-Path $env:RUNNER_TEMP ('ps03-recursos-'+$variante)
New-Item -ItemType Directory -Path $fonte | Out-Null
Copy-Item -LiteralPath (Join-Path $env:RUNNER_TEMP 'distribuicao') -Destination $fonte -Recurse
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'fixture_desligamento.py'),(Join-Path $PSScriptRoot 'homologar.py') -Destination $fonte
$pyOrigem = (& python.exe -c 'import sys;print(sys.base_prefix)').Trim()
$pyCopia = Join-Path $fonte 'python'
New-Item -ItemType Directory -Path $pyCopia | Out-Null
Get-ChildItem -LiteralPath $pyOrigem -File | Where-Object { $_.Name -eq 'python.exe' -or $_.Extension -eq '.dll' } | Copy-Item -Destination $pyCopia
Copy-Item -LiteralPath (Join-Path $pyOrigem 'DLLs') -Destination $pyCopia -Recurse
robocopy.exe (Join-Path $pyOrigem 'Lib') (Join-Path $pyCopia 'Lib') /E /XD site-packages test __pycache__ /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) {throw 'Falha na cópia da biblioteca padrão do Python.'}
$nome = 'exempla-ps03-'+[guid]::NewGuid().ToString('N')
$receptor = $nome + '-sinal'
$hostDeEnsaio = 'ps03.invalid.chatgpt.site'
$chaves = Join-Path $env:RUNNER_TEMP ($receptor + '-tls')
New-Item -ItemType Directory -Path $chaves | Out-Null
$nodeDoRunner = (Get-Command node.exe -CommandType Application).Source
& $nodeDoRunner -e "require('node:sqlite')"
if ($LASTEXITCODE) { throw 'O Node do ensaio precisa de node:sqlite.' }
Copy-Item -LiteralPath $nodeDoRunner -Destination (Join-Path $fonte 'node.exe')
$openssl = Join-Path $env:ProgramFiles 'Git\usr\bin\openssl.exe'
if (-not (Test-Path -LiteralPath $openssl -PathType Leaf)) { $openssl = (Get-Command openssl.exe -CommandType Application).Source }
& $openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj ("/CN="+$hostDeEnsaio) -addext ("subjectAltName=DNS:"+$hostDeEnsaio) -keyout (Join-Path $chaves 'ensaio.key') -out (Join-Path $fonte 'ensaio.crt')
if ($LASTEXITCODE) { throw 'Falha ao gerar o par TLS efêmero do receptor.' }
& python.exe -B (Join-Path $PSScriptRoot 'fixture_desligamento.py') credencial-efemera (Join-Path $fonte 'credencial-temporaria.json')
if ($LASTEXITCODE) { throw 'Falha ao gerar a credencial efêmera.' }
$disco = Join-Path $env:RUNNER_TEMP ('dados-'+$nome)
New-Item -ItemType Directory -Path $disco | Out-Null
$imagem = 'mcr.microsoft.com/windows/server:ltsc2025'
$pythonConvidado = 'C:\Ensaio\python\python.exe'
$fixture = 'C:\Ensaio\fixture_desligamento.py'
$arquivo = if ($DiscoDoSistema) { 'prova-desligamento-sistema.json' } else { 'prova-desligamento.json' }
$destino = Join-Path $env:RUNNER_TEMP $arquivo
$prova = [ordered]@{manifesto_sha256=(Get-FileHash (Join-Path $fonte 'distribuicao/MANIFESTO_PROGRAMA.json')).Hash.ToLowerInvariant(); zip_sha256=$env:SHA_CANDIDATA; isolamento='hyperv'; imagem=$imagem; resultado='INCOMPLETO'}
function Motor {
    & docker.exe @args
    if ($LASTEXITCODE) {throw ('Docker falhou em '+$args[0]+' com código '+$LASTEXITCODE)}
}
function Abrir-Painel {
    Motor exec -d $nome cmd.exe /d /c C:\Lab\Perfil\Abrir_Estudio_Exempla.cmd
}
try {
    $prova.etapa = 'Obter a imagem Windows Server do registro da Microsoft'
    $servico = Get-Service docker -ErrorAction SilentlyContinue
    if ($servico -and $servico.Status -ne 'Running') { Start-Service -InputObject $servico }
    Motor version
    Motor pull $imagem
    $prova.imagem_digest = (Motor image inspect --format '{{index .RepoDigests 0}}' $imagem).Trim()
    $prova.etapa = 'Ligar kernel privado e instalar a pré-release'
    $montagens = @('--mount',("type=bind,source="+$fonte+",target=C:\Ensaio,readonly"))
    if ($DiscoDoSistema) {
        $prova.volume_do_perfil = 'Camada gravável do Windows convidado'
    } else {
        $prova.volume_do_perfil = 'NTFS do host descartável montado em C:\Lab'
        $montagens += @('--mount',("type=bind,source="+$disco+",target=C:\Lab"))
    }
    Motor run -d --isolation=hyperv --memory 1g --name $receptor --mount ("type=bind,source="+$fonte+",target=C:\Ensaio,readonly") --mount ("type=bind,source="+$chaves+",target=C:\ChaveReceptor,readonly") --env EXEMPLA_RECEPTOR_PS03=HYPERV --env PYTHONDONTWRITEBYTECODE=1 $imagem $pythonConvidado -B $fixture servir-sinal
    $ipReceptor = (Motor inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $receptor).Trim()
    if (-not [ipaddress]::TryParse($ipReceptor, [ref]([ipaddress]$null))) { throw 'O segundo convidado não recebeu IP de ensaio.' }
    [IO.File]::WriteAllText((Join-Path $fonte 'receptor-ip.txt'), $ipReceptor, [Text.Encoding]::ASCII)
    Motor run -d --isolation=hyperv --memory 3g --name $nome @montagens --dns $ipReceptor --add-host ("${hostDeEnsaio}:" + $ipReceptor) --env ("EXEMPLA_IP_RECEPTOR_PS03=" + $ipReceptor) --env NODE_EXTRA_CA_CERTS=C:\Ensaio\ensaio.crt --env EXEMPLA_PS03_COM_AGENTE=1 --env EXEMPLA_CONVIDADO_PS03=HYPERV --env EXEMPLA_VALIDACAO_MCP_NATIVO=1 --env PYTHONUTF8=1 --env PYTHONDONTWRITEBYTECODE=1 $imagem ping.exe -t 127.0.0.1
    if ((Motor inspect --format '{{.HostConfig.Isolation}}' $nome).Trim() -ne 'hyperv') {throw 'O convidado precisa de kernel próprio.'}
    $prova.etapa = 'Conferir destino de rede e certificado antes do primeiro envio'
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture conferir-destino
    Motor exec $nome $pythonConvidado -X utf8 -B C:\Ensaio\distribuicao\instalacao.py instalar --raiz C:\Lab\Perfil --python $pythonConvidado
    $prova.etapa = 'Configurar a credencial descartável do agente pela entrada do instalador'
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture configurar-agente
    $prova.etapa = 'Preparar a demanda elegível apenas depois da retomada'
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture preparar
    Abrir-Painel
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture medir-inicial
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture sinal-inicial
    $prova.etapa = 'Desligar em pausa, religar e reabrir pelo atalho'
    $prova.fotografia_em_pausa = (Motor exec $nome cmd.exe /d /c type C:\Lab\Validacao\controle-do-teste.json | Out-String | ConvertFrom-Json).primeiro_boot
    Motor stop --time 5 $nome
    Motor start $nome
    Abrir-Painel
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture medir-pausa
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture reabertura-pausada
    $prova.etapa = 'Aguardar efeito persistido enquanto a aplicação conserva o mutex'
    Motor exec -d $nome $pythonConvidado -X utf8 -B $fixture cortar-ativo
    $ponto = 'C:\Lab\Validacao\corte-em-andamento.json'
    $fim = (Get-Date).AddSeconds(75)
    do {
        Start-Sleep -Seconds 2
        & docker.exe exec $nome cmd.exe /d /c "if exist $ponto (exit 0) else (exit 1)"
        $pronto = $LASTEXITCODE -eq 0
    } until ($pronto -or (Get-Date) -gt $fim)
    if (!$pronto) {throw 'O ponto de corte entre o núcleo e o recibo não foi alcançado.'}
    $prova.etapa = 'Cortar a energia do convidado em atividade, religar e reconciliar'
    $prova.fotografia_no_corte_ativo = (Motor exec $nome cmd.exe /d /c type C:\Lab\Validacao\corte-em-andamento.json | Out-String | ConvertFrom-Json)
    Motor kill $nome
    Motor start $nome
    Abrir-Painel
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture medir-ativo
    Motor exec $nome $pythonConvidado -X utf8 -B $fixture reabertura-ativa
    $prova.ciclos = (Motor exec $nome cmd.exe /d /c type C:\Lab\Validacao\resultado-desligamento.json | Out-String | ConvertFrom-Json)
    $prova.resultado = 'PASSOU'
} catch {
    & docker.exe logs --tail 12 $receptor
    $prova.erro = $_.Exception.Message
    Write-Output ('Falha observada em '+$prova.etapa+' — '+$prova.erro)
    throw
} finally {
    foreach ($registro in @('controle-do-teste','reabertura-pausada','corte-em-andamento','diagnostico')) {
        $conteudo = & docker.exe exec $nome cmd.exe /d /c "type C:\Lab\Validacao\$registro.json" 2>$null
        if ($LASTEXITCODE -eq 0) { $prova[$registro] = ($conteudo | Out-String | ConvertFrom-Json) }
    }
    $prova | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $destino -Encoding utf8
}
# No percurso aprovado o diagnóstico é opcional e o último type pode devolver 1.
# As exceções reais já atravessaram o bloco finally.
exit 0
