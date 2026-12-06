#Requires -Version 5.1
<#
.SYNOPSIS
    Exports the payments review from midPoint and builds the evidence report from it.
.EXAMPLE
    .\scripts\Export-Midpoint.ps1 -OutDir evidence\live
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutDir,
    [string]$BaseUrl = "http://127.0.0.1:8080/midpoint/ws/rest"
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent

$envLine = Get-Content (Join-Path $root ".env") | Where-Object { $_ -like "MIDPOINT_ADMIN_PASSWORD=*" }
if (-not $envLine) { throw "MIDPOINT_ADMIN_PASSWORD missing from .env" }
$password = $envLine.Substring("MIDPOINT_ADMIN_PASSWORD=".Length)
$token = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("administrator:$password"))
$headers = @{ Authorization = "Basic $token"; Accept = "application/json" }

$Campaign = "65bd14f9-04e0-4909-8bfe-a0894f6aacc1"
# Same two roles the campaign reviews, so out-of-scope roles are not reported as unreviewed
$ReviewedRoles = @("8589166e-d10b-4dce-82e0-ce8454a27673", "1fbfcfaf-1df4-4533-a31d-c145942c8c1e")

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

function Save-Json([string]$Method, [string]$Path, [string]$Body, [string]$File) {
    $params = @{ Method = $Method; Uri = "$BaseUrl/$Path"; Headers = $headers; UseBasicParsing = $true }
    if ($Body) { $params.ContentType = "application/json"; $params.Body = $Body }
    $response = Invoke-WebRequest @params
    [IO.File]::WriteAllText((Join-Path $OutDir $File), $response.Content)
}

$roleFilter = ". inOid (" + (($ReviewedRoles | ForEach-Object { "`"$_`"" }) -join ", ") + ")"
Save-Json Post "users/search" '{"query":{}}' "users.json"
Save-Json Post "roles/search" (@{ query = @{ filter = @{ text = $roleFilter } } } | ConvertTo-Json -Depth 5) "roles.json"
# Without include=case midPoint returns only a placeholder for the cases
Save-Json Get "accessCertificationCampaigns/${Campaign}?include=case" $null "campaign.json"

uv run python -m evidence_pack.midpoint_export --users "$OutDir/users.json" --roles "$OutDir/roles.json" `
    --campaign "$OutDir/campaign.json" --out $OutDir
if ($LASTEXITCODE -ne 0) { throw "midpoint_export failed" }

# Access at review start and after it: run again once remediation has finished
uv run python -m evidence_pack.package --hr (Join-Path $root "hr/employees.csv") `
    --access "$OutDir/access.csv" --decisions "$OutDir/decisions.csv" --after "$OutDir/access.csv" |
    Set-Content -Encoding utf8 (Join-Path $OutDir "report.md")
if ($LASTEXITCODE -ne 0) { throw "evidence report failed" }
Write-Host "report  $(Join-Path $OutDir 'report.md')"
