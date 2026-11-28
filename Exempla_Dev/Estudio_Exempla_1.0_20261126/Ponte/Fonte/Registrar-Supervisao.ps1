param([Parameter(Mandatory)][string]$Raiz)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $Raiz).Path
$start=Join-Path $root 'Ponte\Fonte\INICIAR-CONEXAO.ps1'
if (!(Test-Path -LiteralPath (Join-Path $root 'perfil_estudio.json')) -or !(Test-Path -LiteralPath $start)) {
    throw 'Perfil ou supervisor da instalação ausente.'
}
$sha=[Security.Cryptography.SHA256]::Create()
try { $id=[BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($root.ToLowerInvariant()))).Replace('-','').Substring(0,16) }
finally { $sha.Dispose() }
$name="Estudio-Exempla-Supervisao-$id"
$action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "'+$start+'"')
$logged=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$trigger=New-ScheduledTaskTrigger -AtLogOn -User $logged
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { throw "Tarefa existente: $name" }
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -User $logged -RunLevel Limited
