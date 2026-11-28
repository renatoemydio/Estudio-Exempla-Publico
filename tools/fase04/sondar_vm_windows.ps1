$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'Este ensaio exige uma máquina Windows descartável do GitHub.'
}
$prova = [ordered]@{ windows=(Get-CimInstance Win32_OperatingSystem).Caption; convidado_criado=$false; convidado_ligado=$false }
$servico = Get-Service vmms -ErrorAction SilentlyContinue
$prova.servico_vmms = if ($servico) { $servico.Status.ToString() } else { 'Ausente' }
$prova.modulo_hyperv = [bool](Get-Command New-VM -ErrorAction SilentlyContinue)
$prova.extensoes_monitor = (Get-CimInstance Win32_Processor | Select-Object -First 1).VMMonitorModeExtensions
$prova.bytes_livres = (Get-PSDrive -Name ([IO.Path]::GetPathRoot($env:RUNNER_TEMP).Substring(0,1))).Free
$nome = 'Exempla-PS03-'+[Guid]::NewGuid().ToString('N')
try {
    $vm = New-VM -Name $nome -NoVHD -Generation 2 -MemoryStartupBytes 512MB -Path (Join-Path $env:RUNNER_TEMP 'Sonda-PS03')
    $prova.convidado_criado = $true
    Start-VM -VM $vm -ErrorAction Stop
    $prova.convidado_ligado = (Get-VM -Id $vm.Id).State -eq 'Running'
} catch {
    $prova.erro = $_.Exception.GetBaseException().Message.Replace($nome,'<convidado>')
    $prova.erro_id = $_.FullyQualifiedErrorId
}
# O runner inteiro é descartado pelo provedor. Somente a VM identificada acima recebe um comando de energia.
if ($vm -and $prova.convidado_ligado) { Stop-VM -VM $vm -TurnOff -Force -ErrorAction Stop }
$prova | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'prova-sonda-vm.json') -Encoding utf8
$prova | ConvertTo-Json
