param([string]$Saida = (Join-Path $PSScriptRoot 'Estudio_Exempla.exe'))
& (Join-Path $PSScriptRoot 'Compilar-Roslyn.ps1') -Componente Launcher -Saida $Saida
