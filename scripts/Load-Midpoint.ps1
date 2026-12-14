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
$RecomputeTask = "3f6a2d8e-9b41-4c7e-a5d0-7e2b1c9f4a38"
$Clerk = "8589166e-d10b-4dce-82e0-ce8454a27673"
$Approver = "1fbfcfaf-1df4-4533-a31d-c145942c8c1e"
$LeaverTask = "6bd6b703-e4fb-4b3d-a07b-51c8706dfdfc"
$Employee = "2e8f4c1a-6b3d-4f7e-9c5a-8d1b0e2f4a6c"
$UserTemplate = "8a1d5e3b-4c2f-4b9a-a7e6-1f0c3d5b7e92"
$PersonArchetype = "00000000-0000-0000-0000-000000000702"
$ReviewDefinition = "edf9ead9-c7b7-4494-9577-282a949d136b"
$Campaign = "65bd14f9-04e0-4909-8bfe-a0894f6aacc1"
$StartReviewTask = "09fb28f6-5a07-4523-9dee-7418f5258787"

function Send-Object([string]$Collection, [string]$Oid, [string]$File, [string]$Query = "") {
    $body = [IO.File]::ReadAllBytes((Join-Path $root $File))
    Invoke-RestMethod -Method Put -Uri "$BaseUrl/$Collection/$Oid$Query" -Headers $headers `
        -ContentType "application/xml" -Body $body | Out-Null
    Write-Host "loaded  $File"
}

function Wait-Task([string]$Oid) {
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 5
        $task = (Invoke-RestMethod -Uri "$BaseUrl/tasks/$Oid" -Headers $headers).task
    } until ($task.executionState -eq "closed" -or (Get-Date) -gt $deadline)
    if ($task.resultStatus -ne "success") { throw "$($task.name) ended with $($task.resultStatus)" }
    Write-Host "task    $($task.name): success"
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

# Before the resource: the HR import assigns this archetype to every team org it creates
Send-Object "archetypes" "5c9e2a71-4d83-4f06-b1e8-6a2d7f3c9b15" "midpoint/archetypes/team.xml"
# Roles first: the clerk role's SoD rule points at the approver role
Send-Object "resources" $Resource "midpoint/resources/hr-csv.xml"
Send-Object "roles" $Approver "midpoint/roles/payments-approver.xml"
Send-Object "roles" $Clerk "midpoint/roles/ap-clerk.xml"
Send-Object "roles" $Employee "midpoint/roles/employee.xml"
Send-Object "objectTemplates" $UserTemplate "midpoint/object-templates/hr-user.xml"
# HR users carry the Person archetype, whose template overrides the system default
$templateRef = @{ objectModification = @{ itemDelta = @{
    modificationType = "replace"; path = "archetypePolicy/objectTemplateRef"
    value = @{ oid = $UserTemplate; type = "ObjectTemplateType" } } } } | ConvertTo-Json -Depth 8
Invoke-RestMethod -Method Patch -Uri "$BaseUrl/archetypes/$PersonArchetype" -Headers $headers `
    -ContentType "application/json" -Body $templateRef | Out-Null
Send-Object "tasks" $ImportTask "midpoint/tasks/import-hr.xml"
Invoke-RestMethod -Method Post -Uri "$BaseUrl/tasks/$ImportTask/run" -Headers $headers | Out-Null
Wait-Task $ImportTask
# Managers imported before their reports get the team manager relation only on this pass
Send-Object "tasks" $RecomputeTask "midpoint/tasks/recompute-users.xml"
Invoke-RestMethod -Method Post -Uri "$BaseUrl/tasks/$RecomputeTask/run" -Headers $headers | Out-Null
Wait-Task $RecomputeTask

$users = @((Invoke-RestMethod -Method Post -Uri "$BaseUrl/users/search" -Headers $headers `
    -ContentType "application/json" -Body '{"query":{}}').object.object)
$withEmployee = @($users | Where-Object { @($_.assignment).targetRef.oid -contains $Employee })
$activeHr = @($users | Where-Object { $_.personalNumber -and $_.activation.administrativeStatus -ne "disabled" })
Write-Host "birthright Employee: $($withEmployee.Count) of $($activeHr.Count) active HR users"
$mismatch = Compare-Object @($withEmployee.name) @($activeHr.name)
if ($mismatch) { throw "birthright role mismatch: $(($mismatch | ForEach-Object { $_.InputObject }) -join ', ')" }

# Daily from now on: leavers keep their identity but lose every role
Send-Object "tasks" $LeaverTask "midpoint/tasks/remove-leaver-roles.xml"

$clerkUser = Get-UserOid "E1011"
$approverUser = Get-UserOid "E1012"
Write-Host "E1011 + Accounts Payable Clerk -> HTTP $(Add-Role $clerkUser $Clerk)"
Write-Host "E1012 + Payments Approver      -> HTTP $(Add-Role $approverUser $Approver)"
# A department head has no team above them, so this item shows the administrator fallback
Write-Host "E1005 + Payments Approver      -> HTTP $(Add-Role (Get-UserOid "E1005") $Approver)"

$toxic = Add-Role $clerkUser $Approver
Write-Host "E1011 + Payments Approver      -> HTTP $toxic (409 = blocked by SoD)"
if ($toxic -ne 409) { throw "SoD rule did not block the toxic combination" }

# Only once: reloading the campaign would wipe recorded decisions
$existing = $client.GetAsync("$BaseUrl/accessCertificationCampaigns/$Campaign").GetAwaiter().GetResult()
if ($existing.StatusCode -eq [Net.HttpStatusCode]::NotFound) {
    Send-Object "accessCertificationDefinitions" $ReviewDefinition "midpoint/certification/payments-roles-definition.xml"
    # Raw: the normal add resets iteration to 0, and remediation then matches no cases
    Send-Object "accessCertificationCampaigns" $Campaign "midpoint/certification/payments-roles-campaign.xml" "?options=raw"
    Send-Object "tasks" $StartReviewTask "midpoint/tasks/start-payments-review.xml"
    Wait-Task $StartReviewTask
} else {
    Write-Host "review  campaign exists, left as is"
}
