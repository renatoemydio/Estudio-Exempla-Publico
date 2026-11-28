param([string]$Saida = (Join-Path $PSScriptRoot 'Estudio_Exempla_Painel.exe'))
& (Join-Path $PSScriptRoot 'Compilar-Roslyn.ps1') -Componente Painel -Saida $Saida
