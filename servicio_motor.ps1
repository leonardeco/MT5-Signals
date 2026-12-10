# MT5 Senales - motor desatendido como tarea de Windows (adaptado de BOT-IQ).
#
#   .\servicio_motor.ps1 instalar   el vigilante arranca solo, oculto, cada vez que inicias sesion
#   .\servicio_motor.ps1 iniciar    lo arranca ahora (tarea ya instalada)
#   .\servicio_motor.ps1 detener    parada ordenada del motor y del vigilante
#   .\servicio_motor.ps1 estado     si esta corriendo, el ultimo latido y las ultimas lineas del log
#   .\servicio_motor.ps1 quitar     detiene y elimina la tarea
#
# No necesita permisos de administrador: la tarea es de tu usuario y corre al iniciar sesion
# (MetaTrader 5 es un programa de escritorio y necesita una sesion abierta).
# Logs: logs\vigilante.log (reinicios y alertas) y logs\motor.log (salida del motor).

param(
    [Parameter(Position = 0)]
    [ValidateSet("instalar", "iniciar", "detener", "estado", "quitar")]
    [string]$Accion = "estado"
)

$ErrorActionPreference = "Stop"
$TaskName = "MT5 Senales Motor"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Vigilante = Join-Path $Root "vigilante.py"
$LogDir = Join-Path $Root "logs"
$StopFile = Join-Path $LogDir ".detener_vigilante"
$LogFile = Join-Path $LogDir "vigilante.log"
$Heartbeat = Join-Path $LogDir "latido.json"
$LockPort = 47842

function Get-PythonW {
    $venv = Join-Path $Root "venv\Scripts\pythonw.exe"
    if (Test-Path $venv) { return $venv }
    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw "No encuentro pythonw.exe. Instala Python 3.12 (marca 'Add to PATH') o crea venv\ en $Root."
}

function Get-Task { Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }

function Test-Running {
    $c = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $LockPort -State Listen -ErrorAction SilentlyContinue
    return [bool]$c
}

function Stop-Vigilante {
    if (-not (Test-Running)) { Write-Host "El vigilante no esta corriendo."; return }
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    New-Item -ItemType File -Path $StopFile -Force | Out-Null
    Write-Host "Deteniendo motor y vigilante (parada ordenada)..." -NoNewline
    for ($i = 0; $i -lt 90 -and (Test-Running); $i++) { Start-Sleep -Milliseconds 500; Write-Host "." -NoNewline }
    Write-Host ""
    if (Test-Running) { Write-Warning "No se detuvo en 45 s. Revisa $LogFile" } else { Write-Host "Motor detenido." }
}

switch ($Accion) {
    "instalar" {
        $pythonw = Get-PythonW
        $action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$Vigilante`"" -WorkingDirectory $Root
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
        $trigger.Delay = "PT30S"  # deja que la red y MetaTrader se preparen tras iniciar sesion
        $settings = New-ScheduledTaskSettingsSet `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
            -MultipleInstances IgnoreNew
        $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
            -Principal $principal -Description "Motor de MT5 Senales con vigilante (reinicio automatico)." -Force | Out-Null
        Write-Host "Tarea '$TaskName' instalada: el motor arrancara solo cada vez que inicies sesion."
        if (-not (Test-Running)) { Start-ScheduledTask -TaskName $TaskName; Write-Host "Vigilante arrancado en segundo plano." }
        else { Write-Host "Ya hay un vigilante corriendo; la tarea tomara el relevo en el proximo inicio de sesion." }
    }
    "iniciar" {
        if (-not (Get-Task)) { throw "La tarea no esta instalada. Usa: .\servicio_motor.ps1 instalar" }
        if (Test-Running) { Write-Host "El vigilante ya esta corriendo." }
        else { Start-ScheduledTask -TaskName $TaskName; Write-Host "Vigilante arrancado." }
    }
    "detener" { Stop-Vigilante }
    "estado" {
        $t = Get-Task
        Write-Host ("Tarea instalada  : " + $(if ($t) { "si ($($t.State))" } else { "no" }))
        Write-Host ("Vigilante activo : " + $(if (Test-Running) { "si" } else { "no" }))
        if (Test-Path $Heartbeat) {
            $hb = Get-Content $Heartbeat -Raw | ConvertFrom-Json
            $age = [math]::Round(([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000) - $hb.ts)
            Write-Host ("Ultimo latido    : hace $age s (MT5 conectado: $($hb.mt5_connected))")
        }
        if (Test-Path $LogFile) { Write-Host "`nUltimas lineas de $LogFile`n"; Get-Content $LogFile -Tail 15 -Encoding UTF8 }
    }
    "quitar" {
        Stop-Vigilante
        if (Get-Task) { Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false; Write-Host "Tarea eliminada." }
        else { Write-Host "La tarea no estaba instalada." }
    }
}
