#requires -Version 7.0
<#
.SYNOPSIS
Connect to an authorized Altair SCOW Streamable HTTP endpoint and test real public archives.
#>
[CmdletBinding()]
param(
    [string]$Url = $env:EP_MCP_URL,
    [switch]$Codex,
    [switch]$Fixture,
    [string[]]$CandidateId,
    [string]$ReportPath,
    [ValidateRange(1, 360)] [int]$TimeoutSeconds = 120
)

$ErrorActionPreference = 'Stop'

function Read-Secret([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    try { return [System.Net.NetworkCredential]::new('', $secure).Password }
    finally { $secure.Dispose() }
}

# Restrict credentials to the known SCOW HTTPS origin and MCP proxy route.
if (-not $Url) { $Url = Read-Host 'SCOW VSCode forwarded HTTPS URL (PORTS panel)' }
$Url = $Url.Trim().TrimEnd('/')
if (-not $Url.EndsWith('/mcp')) { $Url += '/mcp' }
if ($Url -cnotmatch '^https://science\.china-vo\.org/sp/portal/api/proxy/cluster_admin01/relative/[A-Za-z0-9][A-Za-z0-9-]*/[0-9]+/proxy/[0-9]+/mcp$') {
    throw 'Expected the exact HTTPS SCOW forwarded MCP address. No credentials were sent.'
}

$cookie = $env:EP_SCOW_COOKIE
$token = $env:EP_HTTP_ACCESS_TOKEN
if (-not $cookie) {
    Write-Host 'Open the URL in your signed-in browser, then copy the complete Cookie request header.'
    Write-Host $Url
    try { Start-Process $Url }
    catch { Write-Host 'Open the printed URL manually in your signed-in browser.' }
    Write-Host 'F12 > Network > mcp > Request Headers > Cookie. Enter the value below once.'
    $cookie = Read-Secret 'SCOW Cookie (masked)'
}
if (-not $Fixture -and -not $token) { $token = Read-Secret 'EP MCP access token (masked)' }
if (-not $cookie -or $cookie -match '[\r\n]' -or (-not $Fixture -and $token -cnotmatch '^[A-Za-z0-9_-]{32,256}$')) {
    throw 'Missing or invalid authentication input.'
}

$handler = [System.Net.Http.HttpClientHandler]::new()
$handler.AllowAutoRedirect = $false
$handler.UseCookies = $false
$client = [System.Net.Http.HttpClient]::new($handler)
$client.Timeout = [TimeSpan]::FromSeconds($TimeoutSeconds)
$state = @{session = $null; protocol = '2025-11-25'; sequence = 0}
$report = @{ completed = $false; calls = @() }

function Invoke-Mcp([string]$Method, [hashtable]$Params = @{}, [switch]$Notification, [switch]$Delete) {
    $verb = if ($Delete) { [System.Net.Http.HttpMethod]::Delete } else { [System.Net.Http.HttpMethod]::Post }
    $request = [System.Net.Http.HttpRequestMessage]::new($verb, $Url)
    $response = $null
    try {
        [void]$request.Headers.TryAddWithoutValidation('Cookie', $cookie)
        if ($token) { [void]$request.Headers.TryAddWithoutValidation('X-EP-MCP-Access-Token', $token) }
        [void]$request.Headers.TryAddWithoutValidation('Accept', 'application/json, text/event-stream')
        if ($state.session) {
            [void]$request.Headers.TryAddWithoutValidation('Mcp-Session-Id', $state.session)
            [void]$request.Headers.TryAddWithoutValidation('MCP-Protocol-Version', $state.protocol)
        }
        if (-not $Delete) {
            $body = @{ jsonrpc = '2.0'; method = $Method; params = $Params }
            if (-not $Notification) { $state.sequence++; $body.id = $state.sequence }
            $request.Content = [System.Net.Http.StringContent]::new(($body | ConvertTo-Json -Depth 20 -Compress), [Text.Encoding]::UTF8, 'application/json')
        }
        $response = $client.SendAsync($request).GetAwaiter().GetResult()
        $code = [int]$response.StatusCode
        if (-not $response.IsSuccessStatusCode) {
            throw "MCP $Method returned HTTP $code. For 401, confirm both the current SCOW Cookie and EP access token; for 404/502, confirm the current job and forwarded URL."
        }
        if ($Method -eq 'initialize') {
            $state.session = @($response.Headers.GetValues('Mcp-Session-Id'))[0]
        }
        if ($Notification -or $Delete) { return }
        $reply = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult() | ConvertFrom-Json -Depth 100
        if ($reply.jsonrpc -ne '2.0' -or $reply.id -ne $body.id -or $reply.error -or $null -eq $reply.result) {
            throw "Invalid or failed JSON-RPC response for $Method."
        }
        return $reply.result
    }
    finally {
        if ($response) { $response.Dispose() }
        $request.Dispose()
    }
}

function Test-ScientificTool([string]$Name, [hashtable]$Arguments) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $reply = Invoke-Mcp 'tools/call' @{ name = $Name; arguments = $Arguments }
    $timer.Stop()
    if ($reply.isError -or -not $reply.structuredContent) { throw "Scientific call failed: $Name" }
    $result = $reply.structuredContent
    if ($result.synthetic -isnot [bool] -or $result.synthetic -ne [bool]$Fixture) { throw "Unexpected synthetic flag from $Name; check deployment mode." }
    if (-not $Fixture -and $result.archive_mode -ne 'live') { throw 'Expected live scientific archives; check deployment mode.' }
    Write-Host ("{0}: status={1}, synthetic={2}, elapsed={3:F2}s" -f $Name, $result.status, $result.synthetic, $timer.Elapsed.TotalSeconds)
    $providers = @($result.provider_outcomes | ForEach-Object {
        @{provider = $_.outcome.provider; operation = $_.outcome.operation; status = $_.outcome.status; coverage = $_.outcome.coverage; returned_count = $_.returned_count; total_count = $_.total_count}
    })
    $providers | ForEach-Object { [pscustomobject]$_ } | Format-Table -AutoSize | Out-Host
    $report.calls += @{tool = $Name; candidate_id = $Arguments.candidate_id; status = $result.status; synthetic = $result.synthetic; archive_mode = $result.archive_mode; elapsed_seconds = $timer.Elapsed.TotalSeconds; providers = $providers}
    return $result
}

try {
    $init = Invoke-Mcp 'initialize' @{ protocolVersion = $state.protocol; capabilities = @{}; clientInfo = @{name = 'ep-altair-connect'; version = '1'} }
    $state.protocol = $init.protocolVersion
    if (-not $state.session -or -not $state.protocol) { throw 'Missing MCP initialization session or protocol.' }
    Invoke-Mcp 'notifications/initialized' -Notification
    $list = Invoke-Mcp 'tools/list'
    Write-Host "Connected to $($init.serverInfo.name); $(@($list.tools).Count) tools available."
    $report.connected = $true
    $report.tool_count = @($list.tools).Count

    if ($Fixture) {
        $id = if ($CandidateId) { $CandidateId[0] } else { 'SIM-001' }
        $candidate = Test-ScientificTool 'get_ep_candidate' @{ candidate_id = $id }
        if ($candidate.status -ne 'ok') { throw 'Fixture candidate lookup did not succeed.' }
    }
    else {
        if (-not $CandidateId) {
            $auditPath = Join-Path $PSScriptRoot '../tests/wxt_test/input_audit.json'
            $audit = Get-Content -Raw -LiteralPath $auditPath | ConvertFrom-Json
            $CandidateId = @($audit.shortcut.row_index | Select-Object -First 5 -ExpandProperty id)
            if ($CandidateId.Count -ne 5) { throw 'Expected five candidate IDs in the WXT input audit.' }
        }
        $report.candidate_ids = $CandidateId
        $report.candidates = @()
        foreach ($id in $CandidateId) {
            Write-Host "Real EP candidate investigation: $id"
            $entry = @{candidate_id = $id; completed = $false}
            $report.candidates += $entry
            $candidate = Test-ScientificTool 'get_ep_candidate' @{ candidate_id = $id }
            if ($candidate.status -ne 'ok') {
                $entry.status = $candidate.status
                Write-Warning "Candidate $id is unavailable in this deployment; skipping dependent scientific calls."
                continue
            }
            $validation = Test-ScientificTool 'validate_ep_measurements' @{ candidate_id = $id }
            $vetting = Test-ScientificTool 'vet_ep_candidate' @{ candidate_id = $id }
            $entry.validation_status = $validation.status
            $entry.vetting_status = $vetting.status
            $entry.completed = ($validation.status -in @('ok', 'partial') -and $vetting.status -in @('ok', 'partial') -and @($report.calls[-1].providers | Where-Object { $_.returned_count -gt 0 }).Count -gt 0)
        }
        if (@($report.candidates | Where-Object { -not $_.completed }).Count) {
            throw 'One or more WXT candidates were unavailable or did not return usable scientific evidence. See per-candidate results.'
        }
        Write-Host 'Real candidate investigations completed. Partial results may omit unavailable archives.'
    }
    if ($state.session) { Invoke-Mcp 'session close' -Delete; $state.session = $null }
    $report.completed = $true
    if ($ReportPath) { $report | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $ReportPath -Encoding utf8 }

    if ($Codex) {
        $executable = (Get-Command codex -CommandType Application -ErrorAction Stop).Source
        $info = [Diagnostics.ProcessStartInfo]::new()
        $info.FileName = $executable
        $info.UseShellExecute = $false
        $info.ArgumentList.Add('-c')
        $info.ArgumentList.Add('mcp_servers.ep_altair.url="' + $Url + '"')
        $info.ArgumentList.Add('-c')
        $headers = if ($token) { '{Cookie="EP_SCOW_COOKIE","X-EP-MCP-Access-Token"="EP_HTTP_ACCESS_TOKEN"}' } else { '{Cookie="EP_SCOW_COOKIE"}' }
        $info.ArgumentList.Add('mcp_servers.ep_altair.env_http_headers=' + $headers)
        $info.ArgumentList.Add('-c')
        $info.ArgumentList.Add('mcp_servers.ep_altair.tool_timeout_sec=' + $TimeoutSeconds)
        $info.Environment['EP_SCOW_COOKIE'] = $cookie
        if ($token) { $info.Environment['EP_HTTP_ACCESS_TOKEN'] = $token }
        $process = [Diagnostics.Process]::Start($info)
        [void]$info.Environment.Remove('EP_SCOW_COOKIE')
        [void]$info.Environment.Remove('EP_HTTP_ACCESS_TOKEN')
        try { $process.WaitForExit(); if ($process.ExitCode) { throw "Codex exited with code $($process.ExitCode)." } }
        finally { $process.Dispose() }
    }
}
catch {
    $report.error_type = $_.Exception.GetType().Name
    throw
}
finally {
    if ($state.session) {
        try { Invoke-Mcp 'session close' -Delete } catch { Write-Warning 'MCP session close failed; server idle expiry still applies.' }
    }
    $client.Dispose()
    $handler.Dispose()
    $cookie = $null
    $token = $null
    if ($ReportPath) { $report | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $ReportPath -Encoding utf8 }
}
