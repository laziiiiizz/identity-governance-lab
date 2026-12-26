#Requires -Version 5.1
<#
.SYNOPSIS
    Exports midPoint audit events for a time window as JSON Lines, ready for evidence_pack.midpoint_audit.
.DESCRIPTION
    midPoint's REST interface documents no audit search, so this reads the native audit tables
    (ma_audit_event, ma_audit_delta, ma_audit_ref) through psql in the midpoint_data container.
    The audit log does not say which review decision caused a removal, so each event on a user
    also carries that user's completed review cases (m_access_cert_case).
    It reads only; nothing is written to midPoint or its database.
.EXAMPLE
    .\scripts\Export-MidpointAudit.ps1 -OutFile evidence\run1\midpoint-audit.jsonl -From 2026-12-23T00:00:00Z -To 2026-12-23T02:00:00Z
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutFile,
    [Parameter(Mandatory)][ValidatePattern('^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')][string]$From,
    [Parameter(Mandatory)][ValidatePattern('^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')][string]$To
)

$ErrorActionPreference = "Stop"
if (Test-Path -LiteralPath $OutFile) { throw "$OutFile exists; exports are never overwritten" }
if ([DateTime]::Parse($To) -le [DateTime]::Parse($From)) { throw "-To must be after -From" }

# One row per event; convert_from stops if a delta is not UTF-8
$sql = @"
SELECT json_build_object(
  'id', e.id,
  'timestamp', to_char(e.timestamp AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
  'eventIdentifier', e.eventIdentifier, 'eventType', e.eventType, 'eventStage', e.eventStage,
  'outcome', e.outcome, 'initiatorOid', e.initiatorOid, 'initiatorName', e.initiatorName,
  'channel', e.channel, 'taskOid', e.taskOid, 'requestIdentifier', e.requestIdentifier,
  'deltas', COALESCE((SELECT json_agg(json_build_object('deltaOid', d.deltaOid, 'deltaType', d.deltaType,
      'status', d.status, 'delta', convert_from(d.delta, 'UTF8')) ORDER BY d.checksum)
    FROM ma_audit_delta d WHERE d.recordId = e.id AND d.timestamp = e.timestamp), '[]'::json),
  'refs', COALESCE((SELECT json_agg(json_build_object('name', r.name, 'targetOid', r.targetOid,
      'targetType', r.targetType) ORDER BY r.id)
    FROM ma_audit_ref r WHERE r.recordId = e.id AND r.timestamp = e.timestamp), '[]'::json),
  'reviewCases', COALESCE((SELECT json_agg(json_build_object('campaignOid', c.ownerOid, 'caseId', c.cid,
      'userOid', c.objectRefTargetOid, 'roleOid', c.targetRefTargetOid, 'outcome', c.outcome,
      'remediedAt', to_char(c.remediedTimestamp AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))
      ORDER BY c.ownerOid, c.cid)
    FROM m_access_cert_case c WHERE c.objectRefTargetOid = e.targetOid
      AND c.remediedTimestamp IS NOT NULL), '[]'::json))
FROM ma_audit_event e
WHERE e.timestamp >= :'from' AND e.timestamp < :'to'
ORDER BY e.timestamp, e.id;
"@

$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    $rows = $sql | docker compose exec -T midpoint_data psql -U midpoint -d midpoint -At -v ON_ERROR_STOP=1 -v "from=$From" -v "to=$To" -f -
    if ($LASTEXITCODE -ne 0) { throw "psql failed (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
}
$dir = Split-Path $OutFile -Parent
if ($dir) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
[IO.File]::WriteAllText($OutFile, ((@($rows) -join "`n") + "`n"), [Text.UTF8Encoding]::new($false))
"audit events exported: $(@($rows).Count) -> $OutFile"
