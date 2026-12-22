<#
.SYNOPSIS
  Stops the local llama.cpp server started by start-local-llm.ps1.
#>
$ErrorActionPreference = 'SilentlyContinue'
$root   = Join-Path $env:LOCALAPPDATA 'sonnet-studio'
$server = (Join-Path $root 'llama.cpp\llama-server.exe')

$procs = Get-CimInstance Win32_Process -Filter "Name = 'llama-server.exe'" |
    Where-Object { -not $_.ExecutablePath -or $_.ExecutablePath -ieq $server }

if (-not $procs) {
    Write-Host 'Local LLM is not running.'
    exit 0
}

foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force
    Write-Host "Stopped llama-server (PID $($p.ProcessId))."
}
