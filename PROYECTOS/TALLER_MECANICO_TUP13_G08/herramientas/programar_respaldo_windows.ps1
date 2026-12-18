# Crea una tarea programada de Windows que hace el respaldo todos los días.
# Uso (PowerShell, desde la carpeta del proyecto):   .\herramientas\programar_respaldo_windows.ps1
# Para otra hora:                                      .\herramientas\programar_respaldo_windows.ps1 -Hora "03:30"
# Para quitarla:                                       Unregister-ScheduledTask -TaskName "Respaldo Taller" -Confirm:$false
param([string]$Hora = "02:00")

$bat = Join-Path $PSScriptRoot "respaldar.bat"
if (-not (Test-Path $bat)) { Write-Error "No encuentro $bat"; exit 1 }

$accion = New-ScheduledTaskAction -Execute $bat -Argument "silencioso" -WorkingDirectory (Split-Path $PSScriptRoot)
$disparador = New-ScheduledTaskTrigger -Daily -At $Hora
# StartWhenAvailable: si la compu estaba apagada a esa hora, lo hace apenas se prende.
$config = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Respaldo Taller" -Action $accion -Trigger $disparador -Settings $config `
    -Description "Respaldo diario de la base de datos del sistema de taller" -Force | Out-Null
Write-Host "Listo: se hará un respaldo todos los días a las $Hora (o al prender la compu si estaba apagada)."
Write-Host "Para probarlo ya:  Start-ScheduledTask -TaskName 'Respaldo Taller'   y mirá la carpeta respaldos."
