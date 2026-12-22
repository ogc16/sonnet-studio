<#
.SYNOPSIS
  Starts the local llama.cpp server (Qwen3-4B) that powers the "sonnet" OpenCode agent.

.DESCRIPTION
  Serves unsloth/Qwen3-4B-Instruct-2507-Q4_K_M.gguf on http://127.0.0.1:8080/v1
  under the model alias "sonnet-local". Safe to run repeatedly: exits immediately
  if the server is already healthy.

.EXAMPLE
  .\start-local-llm.ps1
#>
[CmdletBinding()]
param(
    [int]$Port = 8080,
    [int]$Context = 32768,
    # Benchmarked on the 4-core / 8-thread i5-8365U: 6 threads is the sweet spot.
    [int]$Threads = 6,
    [string]$CacheType = 'q8_0',
    [int]$TimeoutSeconds = 240
)

$ErrorActionPreference = 'Stop'
$root      = Join-Path $env:LOCALAPPDATA 'sonnet-studio'
$server    = Join-Path $root 'llama.cpp\llama-server.exe'
$model     = Join-Path $root 'models\Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
$baseUrl   = "http://127.0.0.1:$Port"
$healthUrl = "$baseUrl/health"

if (-not (Test-Path $server)) { throw "llama-server.exe not found at $server" }
if (-not (Test-Path $model))  { throw "Model file not found at $model. Re-download it (see README.md)." }

function Test-LocalLlm {
    try {
        $r = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2 -ErrorAction Stop
        return ($r.status -eq 'ok')
    } catch {
        return $false
    }
}

if (Test-LocalLlm) {
    Write-Host "Local LLM is already running at $baseUrl (model alias: sonnet-local)."
    exit 0
}

$stdout = Join-Path $root 'llama-server.out.log'
$stderr = Join-Path $root 'llama-server.err.log'
$argList = @(
    '-m', $model,
    '--alias', 'sonnet-local',
    '--host', '127.0.0.1',
    '--port', "$Port",
    '-c', "$Context",
    '-np', '1',
    '-t', "$Threads",
    '-fa', 'on',
    '-ctk', $CacheType,
    '-ctv', $CacheType,
    '--no-webui'
)

Write-Host "Starting llama-server (Qwen3-4B Q4_K_M, context $Context, threads $Threads, KV cache $CacheType)..."
Write-Host "First start takes ~10-40 seconds while the model loads into RAM."
$proc = Start-Process -FilePath $server -ArgumentList $argList -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $stdout -RedirectStandardError $stderr

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 750
    if ($proc.HasExited) {
        $tail = ''
        if (Test-Path $stderr) { $tail = (Get-Content $stderr -Tail 30) -join [Environment]::NewLine }
        throw "llama-server exited early (code $($proc.ExitCode)).`n$tail"
    }
    if (Test-LocalLlm) {
        $proc.Refresh()
        $mb = [math]::Round($proc.WorkingSet64 / 1MB)
        Write-Host "Local LLM is ready at $baseUrl (PID $($proc.Id), ~$mb MB RAM, model alias: sonnet-local)."
        exit 0
    }
}

throw "Timed out after $TimeoutSeconds s waiting for llama-server at $healthUrl. See $stderr"
