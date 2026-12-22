<#
.SYNOPSIS
  Launches the local "sonnet" OpenCode director with the local LLM server running.

.DESCRIPTION
  With no extra arguments this opens the interactive OpenCode TUI in this folder,
  already set to the "sonnet" agent and the local/sonnet-4b model. While the TUI
  opens, the LLM's prompt cache is warmed in the background so the first reply is
  much faster once the cache is ready.

  Extra arguments are forwarded to `opencode`, for example:
    .\run-sonnet.ps1 run "Make an 8 second cosmic clip called STARBOUND"
    .\run-sonnet.ps1 run --auto "A rainy noir city clip with the caption NIGHT SHIFT"
    .\run-sonnet.ps1 models

.PARAMETER NoStart
  Skip starting llama-server (use it if you already started it yourself).

.PARAMETER NoWarmup
  Skip warming the LLM prompt cache.

.EXAMPLE
  .\run-sonnet.ps1
#>
[CmdletBinding()]
param(
    [switch]$NoStart,
    [switch]$NoWarmup,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = 'Stop'

if (-not $NoStart) {
    & (Join-Path $PSScriptRoot 'start-local-llm.ps1')
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Push-Location $PSScriptRoot
try {
    $interactive = -not ($Rest -and $Rest.Count -gt 0)

    # In interactive mode, warm the prompt cache while the user is typing.
    # With `run ...` arguments OpenCode's request arrives right away, so a
    # separate warmup would only queue in front of it; skip it there.
    if ($interactive -and -not $NoWarmup) {
        $warm = Join-Path $PSScriptRoot 'warmup-local-llm.ps1'
        if (Test-Path $warm) {
            Write-Host 'Warming the local LLM prompt cache in the background (first time takes a few minutes on CPU; harmless if it is already warm).'
            Start-Job -Name sonnet-warmup -ScriptBlock { param($p) & $p } -ArgumentList $warm | Out-Null
        }
    }

    if ($interactive) {
        & opencode
    } else {
        & opencode @Rest
    }
    exit $LASTEXITCODE
} finally {
    Get-Job -Name sonnet-warmup -ErrorAction SilentlyContinue | Remove-Job -Force -ErrorAction SilentlyContinue
    Pop-Location
}
