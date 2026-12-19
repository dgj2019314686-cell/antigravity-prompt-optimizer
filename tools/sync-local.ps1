<#
.SYNOPSIS
  Sync runtime plugin files from this GitHub repository into the local
  Antigravity plugin directory (`~/.gemini/config/plugins/prompt-optimizer`).
#>
param(
  [string]$TargetDir = (Join-Path $env:USERPROFILE ".gemini\config\plugins\prompt-optimizer")
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot

New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
Copy-Item (Join-Path $RepoRoot "plugin.json") -Destination $TargetDir -Force
Copy-Item (Join-Path $RepoRoot "mcp_config.json") -Destination $TargetDir -Force
Copy-Item (Join-Path $RepoRoot "README.md") -Destination $TargetDir -Force
Copy-Item (Join-Path $RepoRoot "assets") -Destination $TargetDir -Recurse -Force
Copy-Item (Join-Path $RepoRoot "skills") -Destination $TargetDir -Recurse -Force
Copy-Item (Join-Path $RepoRoot "mcp") -Destination $TargetDir -Recurse -Force

$UiDist = Join-Path $TargetDir "ui\dist"
New-Item -ItemType Directory -Path $UiDist -Force | Out-Null
Copy-Item (Join-Path $RepoRoot "ui\dist\app.html") -Destination (Join-Path $UiDist "app.html") -Force

Get-ChildItem $TargetDir -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
  Remove-Item -Recurse -Force

Write-Output "Synced plugin 'prompt-optimizer' to: $TargetDir"
