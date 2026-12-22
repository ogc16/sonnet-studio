<#
.SYNOPSIS
  Pre-fills llama-server's prompt cache with the sonnet agent's system prompt and tool definitions.

.DESCRIPTION
  On a CPU-only machine the first OpenCode request spends several minutes in prompt
  processing before the model can emit its first token. This script sends the request
  template in studio\warmup-request.json (the exact system prompt + tool definitions
  OpenCode sends for the "sonnet" agent, with a 1-token reply limit), so llama-server's
  KV cache already holds that prefix. Real requests then only evaluate the user's text.

  Running it against an already-warm server is cheap (it reuses the cached prefix).
  If you change the agent prompt or its permissions, regenerate the template (see README);
  a stale template is harmless, it just reuses less of the prefix.

.EXAMPLE
  .\warmup-local-llm.ps1
#>
[CmdletBinding()]
param(
    [int]$Port = 8080,
    [string]$Template = (Join-Path $PSScriptRoot 'studio\warmup-request.json'),
    [int]$TimeoutSeconds = 900
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $Template)) { throw "Warmup template not found: $Template" }

$health = "http://127.0.0.1:$Port/health"
try {
    $h = Invoke-RestMethod -Uri $health -TimeoutSec 3 -ErrorAction Stop
    if ($h.status -ne 'ok') { throw 'not ok' }
} catch {
    throw "llama-server is not ready at $health. Start it with .\start-local-llm.ps1 first."
}

$uri = "http://127.0.0.1:$Port/v1/chat/completions"
$sw = [Diagnostics.Stopwatch]::StartNew()
$resp = Invoke-RestMethod -Uri $uri -Method Post -InFile $Template -ContentType 'application/json' -TimeoutSec $TimeoutSeconds
$sw.Stop()

$usage = $resp.usage
$prompt = if ($usage) { $usage.prompt_tokens } else { '?' }
$cached = if ($usage -and $usage.prompt_tokens_details) { $usage.prompt_tokens_details.cached_tokens } else { 0 }
$done = if ($usage) { $usage.completion_tokens } else { '?' }
Write-Host ("LLM prompt cache warmed in {0:N1} s (prompt tokens: {1}, reused from cache: {2}, generated: {3})." -f $sw.Elapsed.TotalSeconds, $prompt, $cached, $done)
