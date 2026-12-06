#Requires -Version 5.1
<#
.SYNOPSIS
    Closes the payments review after the reviewer has decided and removes revoked access.
.EXAMPLE
    .\scripts\Complete-Review.ps1
#>
[CmdletBinding()]
param(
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
$CloseTask = "5b0d2c71-8e44-4f3a-9a1e-2f6c0d7b9e13"
$RemediateTask = "7c3e9a52-1b6d-4c8f-b2e0-4a9d3f5e8c21"

function Get-Campaign {
    (Invoke-RestMethod -Uri "$BaseUrl/accessCertificationCampaigns/${Campaign}?include=case" -Headers $headers).accessCertificationCampaign
}

function Invoke-Task([string]$Oid, [string]$File) {
    $body = [IO.File]::ReadAllBytes((Join-Path $root $File))
    Invoke-RestMethod -Method Put -Uri "$BaseUrl/tasks/$Oid" -Headers $headers `
        -ContentType "application/xml" -Body $body | Out-Null
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 5
        $task = (Invoke-RestMethod -Uri "$BaseUrl/tasks/$Oid" -Headers $headers).task
    } until ($task.executionState -eq "closed" -or (Get-Date) -gt $deadline)
    if ($task.resultStatus -ne "success") { throw "$($task.name) ended with $($task.resultStatus)" }
    Write-Host "task    $($task.name): success"
}

# Steps follow the campaign state, so a second run only re-checks
if ((Get-Campaign).state -eq "inReviewStage") {
    Invoke-Task $CloseTask "midpoint/tasks/close-payments-review.xml"
}
if ((Get-Campaign).state -in @("reviewStageDone", "inRemediation")) {
    Invoke-Task $RemediateTask "midpoint/tasks/remediate-payments-review.xml"
}

# The remediation task reports success even when it matched no cases
$campaign = Get-Campaign
$revoked = @($campaign.case) | Where-Object { $_.outcome -match "#(revoke|reduce)$" }
$pending = @($revoked | Where-Object { -not $_.remediedTimestamp })
Write-Host "review  $($campaign.state): $(@($revoked).Count) revoked, $($pending.Count) not removed"
if ($pending.Count -gt 0) { throw "revoked access still in place for $($pending.Count) case(s)" }
