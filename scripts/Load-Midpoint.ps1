#Requires -Version 5.1
<#
.SYNOPSIS
    Loads the lab configuration into a running midPoint and proves the SoD rule.
.EXAMPLE
    docker compose up -d
    .\scripts\Load-Midpoint.ps1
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

Add-Type -AssemblyName System.Net.Http
# Windows PowerShell 5.1 web cmdlets drop the 409 body midPoint sends on a policy violation; HttpClient keeps the status
$client = New-Object System.Net.Http.HttpClient
$client.DefaultRequestHeaders.Authorization = New-Object System.Net.Http.Headers.AuthenticationHeaderValue("Basic", $token)

$Resource = "434860a4-8dc5-4928-895d-47b8ca254984"
$ImportTask = "eb33e552-48dd-4132-ad9c-9dbabec4a109"
$Clerk = "8589166e-d10b-4dce-82e0-ce8454a27673"
$Approver = "1fbfcfaf-1df4-4533-a31d-c145942c8c1e"
$LeaverTask = "6bd6b703-e4fb-4b3d-a07b-51c8706dfdfc"

function Send-Object([string]$Collection, [string]$Oid, [string]$File) {
    $body = [IO.File]::ReadAllBytes((Join-Path $root $File))
    Invoke-RestMethod -Method Put -Uri "$BaseUrl/$Collection/$Oid" -Headers $headers `
        -ContentType "application/xml" -Body $body | Out-Null
    Write-Host "loaded  $File"
}

function Get-UserOid([string]$Name) {
    $query = @{ query = @{ filter = @{ text = "name = `"$Name`"" } } } | ConvertTo-Json -Depth 5
    $result = Invoke-RestMethod -Method Post -Uri "$BaseUrl/users/search" -Headers $headers `
        -ContentType "application/json" -Body $query
    $user = @($result.object.object) | Where-Object { $_.name -eq $Name }
    if (-not $user) { throw "user $Name not found" }
    $user.oid
}

function Get-RoleOids([string]$UserOid) {
    $user = (Invoke-RestMethod -Uri "$BaseUrl/users/$UserOid" -Headers $headers).user
    @($user.assignment) | ForEach-Object { $_.targetRef.oid }
}

# Returns the HTTP status so a refused assignment is a result, not a crash
function Add-Role([string]$UserOid, [string]$RoleOid) {
    if ((Get-RoleOids $UserOid) -contains $RoleOid) { return 200 }
    $delta = @{ objectModification = @{ itemDelta = @{
        modificationType = "add"; path = "assignment"
        value = @{ targetRef = @{ oid = $RoleOid; type = "RoleType" } } } } } | ConvertTo-Json -Depth 8
    $request = New-Object System.Net.Http.HttpRequestMessage(
        (New-Object System.Net.Http.HttpMethod "PATCH"), "$BaseUrl/users/$UserOid")
    $request.Content = New-Object System.Net.Http.StringContent($delta, [Text.Encoding]::UTF8, "application/json")
    $response = $client.SendAsync($request).GetAwaiter().GetResult()
    [int]$response.StatusCode
}

# Roles first: the clerk role's SoD rule points at the approver role
Send-Object "resources" $Resource "midpoint/resources/hr-csv.xml"
Send-Object "roles" $Approver "midpoint/roles/payments-approver.xml"
Send-Object "roles" $Clerk "midpoint/roles/ap-clerk.xml"
Send-Object "tasks" $ImportTask "midpoint/tasks/import-hr.xml"
Invoke-RestMethod -Method Post -Uri "$BaseUrl/tasks/$ImportTask/run" -Headers $headers | Out-Null

$deadline = (Get-Date).AddMinutes(3)
do {
    Start-Sleep -Seconds 5
    $task = (Invoke-RestMethod -Uri "$BaseUrl/tasks/$ImportTask" -Headers $headers).task
} until ($task.executionState -eq "closed" -or (Get-Date) -gt $deadline)
if ($task.resultStatus -ne "success") { throw "HR import ended with $($task.resultStatus)" }
Write-Host "import  $($task.resultStatus)"

# Daily from now on: leavers keep their identity but lose every role
Send-Object "tasks" $LeaverTask "midpoint/tasks/remove-leaver-roles.xml"

$clerkUser = Get-UserOid "E1011"
$approverUser = Get-UserOid "E1012"
Write-Host "E1011 + Accounts Payable Clerk -> HTTP $(Add-Role $clerkUser $Clerk)"
Write-Host "E1012 + Payments Approver      -> HTTP $(Add-Role $approverUser $Approver)"

$toxic = Add-Role $clerkUser $Approver
Write-Host "E1011 + Payments Approver      -> HTTP $toxic (409 = blocked by SoD)"
if ($toxic -ne 409) { throw "SoD rule did not block the toxic combination" }
