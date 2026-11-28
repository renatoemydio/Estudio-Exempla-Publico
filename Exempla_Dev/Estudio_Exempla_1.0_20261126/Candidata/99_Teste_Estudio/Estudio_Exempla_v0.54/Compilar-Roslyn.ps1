param(
    [Parameter(Mandatory)][ValidateSet('Painel','Launcher')][string]$Componente,
    [Parameter(Mandatory)][string]$Saida
)
$ErrorActionPreference = 'Stop'
# PowerShell 7 distribui as APIs do Roslyn. O alvo continua sendo o .NET Framework da máquina.
if ($PSVersionTable.PSEdition -ne 'Core') {
    & pwsh.exe -NoProfile -NonInteractive -File $PSCommandPath -Componente $Componente -Saida $Saida
    exit $LASTEXITCODE
}
$framework = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319'
$refs = [Collections.Generic.List[Microsoft.CodeAnalysis.MetadataReference]]::new()
foreach ($nome in 'mscorlib','System','System.Core','System.Drawing','System.Windows.Forms','System.Web.Extensions') {
    $refs.Add([Microsoft.CodeAnalysis.MetadataReference]::CreateFromFile((Join-Path $framework "$nome.dll")))
}
$trees = [Collections.Generic.List[Microsoft.CodeAnalysis.SyntaxTree]]::new()
foreach ($nome in "$Componente.cs",'PerfilEstudio.cs') {
    $source = [IO.File]::ReadAllText((Join-Path $PSScriptRoot $nome))
    $trees.Add([Microsoft.CodeAnalysis.CSharp.CSharpSyntaxTree]::ParseText($source, $null, $nome))
}
$kind = if ($Componente -eq 'Painel') { 'WindowsApplication' } else { 'ConsoleApplication' }
$options = [Microsoft.CodeAnalysis.CSharp.CSharpCompilationOptions]::new([Microsoft.CodeAnalysis.OutputKind]$kind)
$options = $options.WithOptimizationLevel('Release').WithPlatform('X64').WithDeterministic($true)
$name = if ($Componente -eq 'Painel') { 'Estudio_Exempla_Painel' } else { 'Estudio_Exempla' }
$build = [Microsoft.CodeAnalysis.CSharp.CSharpCompilation]::Create($name,$trees,$refs,$options)
$stream = [IO.MemoryStream]::new()
try {
    $result = $build.Emit($stream)
    if (!$result.Success) { throw (($result.Diagnostics | ForEach-Object ToString) -join [Environment]::NewLine) }
    [IO.File]::WriteAllBytes([IO.Path]::GetFullPath($Saida),$stream.ToArray())
} finally { $stream.Dispose() }
