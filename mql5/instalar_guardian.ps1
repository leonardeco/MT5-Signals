# Instala el EA Guardian en MetaTrader 5: copia mql5\GuardianSenales.mq5 a la carpeta de expertos del terminal
# y lo compila con MetaEditor. Despues hay que adjuntarlo a un grafico (lo explica al final).
#
#   .\mql5\instalar_guardian.ps1
#   .\mql5\instalar_guardian.ps1 -Mt5Dir "D:\MetaTrader 5"     (si MT5 no esta en la ruta por defecto)
#
# Repetirlo tras cambiar el .mq5 actualiza el EA; en MetaTrader basta con volver a adjuntarlo.

param([string]$Mt5Dir = "C:\Program Files\MetaTrader 5")

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Source = Join-Path $Here "GuardianSenales.mq5"
$Editor = Join-Path $Mt5Dir "MetaEditor64.exe"
if (-not (Test-Path $Editor)) { throw "No encuentro MetaEditor64.exe en $Mt5Dir. Usa -Mt5Dir con la carpeta de MetaTrader 5." }

# Carpeta de datos del terminal: la que tiene origin.txt apuntando a esta instalacion
$Terminals = Join-Path $env:APPDATA "MetaQuotes\Terminal"
$Data = $null
foreach ($dir in Get-ChildItem $Terminals -Directory -ErrorAction SilentlyContinue) {
    $origin = Join-Path $dir.FullName "origin.txt"
    if ((Test-Path $origin) -and ((Get-Content $origin -Raw -Encoding Unicode).Trim() -eq $Mt5Dir.TrimEnd('\'))) {
        $Data = $dir.FullName
        break
    }
}
if (-not $Data) { throw "No encuentro la carpeta de datos de $Mt5Dir en $Terminals. Abre MetaTrader 5 una vez y repite." }

$TargetDir = Join-Path $Data "MQL5\Experts\MT5Senales"
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$Target = Join-Path $TargetDir "GuardianSenales.mq5"
Copy-Item $Source $Target -Force

$Log = Join-Path $TargetDir "compilacion.log"
Start-Process -FilePath $Editor -ArgumentList "/compile:`"$Target`"", "/log:`"$Log`"" -Wait
$Result = Get-Content $Log -Encoding Unicode | Where-Object { $_ -match "Result:|error" }
$Result | ForEach-Object { Write-Host $_ }
if (-not (Test-Path (Join-Path $TargetDir "GuardianSenales.ex5")) -or ($Result -match "[1-9]\d* errors?")) {
    throw "La compilacion fallo. Revisa $Log"
}

Write-Host ""
Write-Host "EA Guardian instalado en: $TargetDir"
Write-Host ""
Write-Host "Falta adjuntarlo en MetaTrader 5 (una sola vez):"
Write-Host "  1. Panel Navigator > Expert Advisors > clic derecho > Refresh."
Write-Host "  2. Arrastra MT5Senales > GuardianSenales a cualquier grafico (por ejemplo EURUSD H1)."
Write-Host "  3. En la ventana que se abre, pestana Common: marca 'Allow Algo Trading' y pulsa OK."
Write-Host "  4. Enciende el boton 'Algo Trading' de la barra superior (debe quedar verde)."
Write-Host "  En la esquina superior derecha del grafico aparece el EA; en la pestana Experts, 'Guardian en marcha'."
