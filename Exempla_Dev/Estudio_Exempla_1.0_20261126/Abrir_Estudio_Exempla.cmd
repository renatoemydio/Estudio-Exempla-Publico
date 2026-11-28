@echo off
setlocal
set "ESTUDIO_EXEMPLA_RAIZ=%~dp0"
start "" "%~dp099_Teste_Estudio\Estudio_Exempla_v0.54\Estudio_Exempla_Painel.exe"
if exist "%~dp0Ponte\Fonte\.private\credencial.dpapi" powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -File "%~dp0Ponte\Fonte\INICIAR-CONEXAO.ps1"
