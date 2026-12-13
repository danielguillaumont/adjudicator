<#
.SYNOPSIS
    Runs Maester, ScubaGear and/or Prowler with your existing sign-in, then uploads the
    JSON results to Adjudicator with an ingest token.

.DESCRIPTION
    Works in Windows PowerShell 5.1 and PowerShell 7. Schedule it as a Windows
    Scheduled Task to collect daily (see docs/collection.md).

    The ingest token can only upload runs for one tenant; it can't read
    anything. Store it with Export-Clixml so Windows protects it for your
    account (DPAPI), or pass it in the ADJ_INGEST_TOKEN environment variable
    (for example from a GitHub Actions secret). It is never printed.

    Maester and ScubaGear (PowerShell modules) and Prowler (pip install prowler)
    must already be installed and able to sign in, as you'd run them by hand. This script does not sign in to Microsoft 365 and
    never changes your tenant.

.PARAMETER AdjudicatorUrl
    Where Adjudicator runs, e.g. http://127.0.0.1:3000. HTTPS is required for
    any other host, so the token never crosses a network in clear text.

.PARAMETER Tool
    Maester, ScubaGear, Prowler, Both (Maester and ScubaGear) or All.

.PARAMETER ProwlerArguments
    Sign-in arguments for prowler m365, e.g. @('--browser-auth', '--tenant-id', '<id>')
    or @('--certificate-auth', '--certificate-path', '<pfx>'). Default: --az-cli-auth.

.PARAMETER TokenPath
    A file written by:
        Read-Host -AsSecureString 'Ingest token' | Export-Clixml <path>

.PARAMETER ResultFile
    Upload this existing results file instead of running the tool (with
    one tool, not Both or All).

.EXAMPLE
    .\Invoke-AdjudicatorCollection.ps1 -AdjudicatorUrl http://127.0.0.1:3000 -Tool Maester -TokenPath "$env:USERPROFILE\.adjudicator\ingest-token.xml"

.EXAMPLE
    $env:ADJ_INGEST_TOKEN = '...'
    .\Invoke-AdjudicatorCollection.ps1 -AdjudicatorUrl https://adjudicator.example -Tool Maester -ResultFile .\test-results\TestResults.json
#>
[CmdletBinding()]
param(
    [string]$AdjudicatorUrl,
    [ValidateSet('Maester', 'ScubaGear', 'Prowler', 'Both', 'All')]
    [string]$Tool = 'Maester',
    [string]$TokenPath,
    [string]$OutputFolder,
    [string]$MaesterTestsPath,
    [string[]]$ScubaProductNames = @('aad', 'defender', 'exo', 'sharepoint', 'teams'),
    [hashtable]$ScubaParameters = @{},
    [string[]]$ProwlerArguments = @('--az-cli-auth'),
    [string]$ResultFile,
    [int]$TimeoutSeconds = 300
)

Set-StrictMode -Version 2.0

$script:ClientName = 'collector'
$script:LoopbackHosts = @('127.0.0.1', 'localhost', '::1', '[::1]')

function Test-AdjudicatorUrl {
    <# Returns the base URL without a trailing slash, or throws with what to fix. #>
    param([Parameter(Mandatory)][string]$Url)
    $uri = $null
    if (-not [System.Uri]::TryCreate($Url.Trim(), [System.UriKind]::Absolute, [ref]$uri)) {
        throw "AdjudicatorUrl '$Url' isn't a valid URL. Example: http://127.0.0.1:3000"
    }
    if ($uri.Scheme -ne 'https' -and $uri.Scheme -ne 'http') {
        throw "AdjudicatorUrl must start with https:// (or http:// for this machine)."
    }
    if ($uri.UserInfo) {
        throw 'Remove the user name or password from AdjudicatorUrl.'
    }
    if ($uri.Scheme -eq 'http' -and ($script:LoopbackHosts -notcontains $uri.Host)) {
        throw "Use https:// for $($uri.Host): the ingest token must not cross a network in clear text."
    }
    return $uri.GetLeftPart([System.UriPartial]::Path).TrimEnd('/')
}

function Get-AdjudicatorToken {
    <# The ingest token from -TokenPath (Export-Clixml) or $env:ADJ_INGEST_TOKEN. #>
    param([string]$TokenPath)
    $token = $null
    if ($TokenPath) {
        if (-not (Test-Path -LiteralPath $TokenPath -PathType Leaf)) {
            throw "TokenPath '$TokenPath' doesn't exist. Create it with: Read-Host -AsSecureString 'Ingest token' | Export-Clixml '$TokenPath'"
        }
        $stored = Import-Clixml -LiteralPath $TokenPath
        if ($stored -is [System.Security.SecureString]) {
            $token = [System.Net.NetworkCredential]::new('', $stored).Password
        }
        else {
            throw "TokenPath '$TokenPath' doesn't hold a secure string. Create it with Read-Host -AsSecureString | Export-Clixml."
        }
    }
    elseif ($env:ADJ_INGEST_TOKEN) {
        $token = $env:ADJ_INGEST_TOKEN
    }
    if (-not $token) {
        throw 'No ingest token. Create one in Adjudicator (Setup > Collection), then pass -TokenPath or set ADJ_INGEST_TOKEN.'
    }
    $token = $token.Trim()
    if ($token -notmatch '^adj_ingest_[0-9a-f]{12}_[A-Za-z0-9_-]{43}$') {
        throw "That isn't an Adjudicator ingest token (they start with 'adj_ingest_'). Create a new one under Setup > Collection."
    }
    return $token
}

function Test-AdjudicatorCommand {
    param([Parameter(Mandatory)][string]$Name)
    return [bool](Get-Command -Name $Name -ErrorAction SilentlyContinue)
}

function Invoke-MaesterCollection {
    <# Runs Maester and returns the path of its JSON results. #>
    param([Parameter(Mandatory)][string]$OutputFolder, [string]$TestsPath)
    if (-not (Test-AdjudicatorCommand 'Invoke-Maester')) {
        throw 'Maester is not installed. Run: Install-Module Maester -Scope CurrentUser, then Connect-Maester.'
    }
    $json = Join-Path $OutputFolder ('maester-{0}.json' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
    $arguments = @{ OutputJsonFile = $json; NonInteractive = $true }
    if ($TestsPath) { $arguments.Path = $TestsPath }
    Invoke-Maester @arguments | Out-Null
    if (-not (Test-Path -LiteralPath $json -PathType Leaf)) {
        throw "Maester finished but wrote no results to $json. Run Invoke-Maester by hand to see why."
    }
    return $json
}

function Invoke-ScubaCollection {
    <# Runs ScubaGear and returns the path of its newest ScubaResults*.json. #>
    param(
        [Parameter(Mandatory)][string]$OutputFolder,
        [string[]]$ProductNames,
        [hashtable]$Extra = @{}
    )
    if (-not (Test-AdjudicatorCommand 'Invoke-SCuBA')) {
        throw 'ScubaGear is not installed. Run: Install-Module ScubaGear -Scope CurrentUser, then Initialize-SCuBA.'
    }
    $started = Get-Date
    $arguments = @{ ProductNames = $ProductNames; OutPath = $OutputFolder; Quiet = $true }
    foreach ($key in $Extra.Keys) { $arguments[$key] = $Extra[$key] }
    Invoke-SCuBA @arguments | Out-Null
    $found = Get-ChildItem -LiteralPath $OutputFolder -Recurse -File -Filter 'ScubaResults*.json' |
        Where-Object { $_.LastWriteTime -ge $started.AddSeconds(-5) } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $found) {
        throw "ScubaGear finished but no ScubaResults*.json appeared under $OutputFolder. Run Invoke-SCuBA by hand to see why."
    }
    return $found.FullName
}

function Invoke-ProwlerCollection {
    <# Runs prowler m365 with JSON-OCSF output and returns the path of the new .ocsf.json file. #>
    param(
        [Parameter(Mandatory)][string]$OutputFolder,
        [string[]]$Arguments = @('--az-cli-auth')
    )
    if (-not (Test-AdjudicatorCommand 'prowler')) {
        throw 'Prowler is not installed. Run: pip install prowler, then prowler m365 --help.'
    }
    $started = Get-Date
    $all = @('m365') + $Arguments + @('-M', 'json-ocsf', '-o', $OutputFolder)
    & prowler @all | Out-Null
    # Prowler exits 3 when checks fail; that is a normal result, not an error.
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 3) {
        throw "Prowler exited with code $LASTEXITCODE. Run prowler m365 by hand to see why."
    }
    $found = Get-ChildItem -LiteralPath $OutputFolder -Recurse -File -Filter '*.ocsf.json' |
        Where-Object { $_.LastWriteTime -ge $started.AddSeconds(-5) } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $found) {
        throw "Prowler finished but no .ocsf.json file appeared under $OutputFolder. Run prowler m365 by hand to see why."
    }
    return $found.FullName
}

function New-AdjudicatorUploadRequest {
    <# The HTTP request for POST /api/ingest/runs (multipart: tool + file). #>
    param(
        [Parameter(Mandatory)][string]$BaseUrl,
        [Parameter(Mandatory)][string]$Token,
        [Parameter(Mandatory)][ValidateSet('maester', 'scubagear', 'prowler')][string]$ToolName,
        [Parameter(Mandatory)][string]$Path
    )
    Add-Type -AssemblyName System.Net.Http
    $bytes = [System.IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $Path).Path)
    $content = [System.Net.Http.MultipartFormDataContent]::new()
    $content.Add([System.Net.Http.StringContent]::new($ToolName), 'tool')
    $file = [System.Net.Http.ByteArrayContent]::new($bytes)
    $file.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::new('application/json')
    $content.Add($file, 'file', [System.IO.Path]::GetFileName($Path))
    $request = [System.Net.Http.HttpRequestMessage]::new([System.Net.Http.HttpMethod]::Post, "$BaseUrl/api/ingest/runs")
    $request.Headers.Authorization = [System.Net.Http.Headers.AuthenticationHeaderValue]::new('Bearer', $Token)
    $request.Headers.Add('X-Adjudicator-Client', $script:ClientName)
    $request.Content = $content
    return $request
}

function Send-AdjudicatorRun {
    <# Uploads one results file. Returns the API's answer; throws its message on failure. #>
    param(
        [Parameter(Mandatory)][string]$BaseUrl,
        [Parameter(Mandatory)][string]$Token,
        [Parameter(Mandatory)][string]$ToolName,
        [Parameter(Mandatory)][string]$Path,
        [int]$TimeoutSeconds = 300
    )
    if ([System.Net.ServicePointManager]::SecurityProtocol -ne 0) {
        [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor [System.Net.SecurityProtocolType]::Tls12
    }
    $request = New-AdjudicatorUploadRequest -BaseUrl $BaseUrl -Token $Token -ToolName $ToolName -Path $Path
    $handler = [System.Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect = $false
    $client = [System.Net.Http.HttpClient]::new($handler)
    $client.Timeout = [TimeSpan]::FromSeconds($TimeoutSeconds)
    try {
        $response = $client.SendAsync($request).GetAwaiter().GetResult()
        $body = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
        $status = [int]$response.StatusCode
        $detail = $null
        try { $parsed = $body | ConvertFrom-Json } catch { $parsed = $null }
        if ($parsed -and ($parsed.PSObject.Properties.Name -contains 'detail')) { $detail = [string]$parsed.detail }
        if ($status -lt 200 -or $status -ge 300) {
            if (-not $detail) { $detail = "HTTP $status" }
            throw "Adjudicator refused the $ToolName upload (HTTP $status): $detail"
        }
        return $parsed
    }
    finally {
        $request.Dispose()
        $client.Dispose()
    }
}

function Invoke-AdjudicatorCollection {
    [CmdletBinding()]
    param(
        [string]$AdjudicatorUrl,
        [string]$Tool = 'Maester',
        [string]$TokenPath,
        [string]$OutputFolder,
        [string]$MaesterTestsPath,
        [string[]]$ScubaProductNames = @('aad', 'defender', 'exo', 'sharepoint', 'teams'),
        [hashtable]$ScubaParameters = @{},
        [string[]]$ProwlerArguments = @('--az-cli-auth'),
        [string]$ResultFile,
        [int]$TimeoutSeconds = 300
    )
    if (-not $AdjudicatorUrl) { throw 'Pass -AdjudicatorUrl, e.g. http://127.0.0.1:3000' }
    $base = Test-AdjudicatorUrl -Url $AdjudicatorUrl
    $token = Get-AdjudicatorToken -TokenPath $TokenPath
    if ($ResultFile -and $Tool -in @('Both', 'All')) { throw 'With -ResultFile, choose one tool: -Tool Maester, ScubaGear or Prowler.' }
    if (-not $OutputFolder) {
        $temp = [System.IO.Path]::GetTempPath()
        $OutputFolder = Join-Path $temp 'adjudicator-collection'
    }
    if (-not $ResultFile) { New-Item -ItemType Directory -Force -Path $OutputFolder | Out-Null }

    $tools = switch ($Tool) {
        'Both' { @('Maester', 'ScubaGear') }
        'All' { @('Maester', 'ScubaGear', 'Prowler') }
        default { @($Tool) }
    }
    $results = @()
    foreach ($name in $tools) {
        if ($ResultFile) {
            if (-not (Test-Path -LiteralPath $ResultFile -PathType Leaf)) { throw "ResultFile '$ResultFile' doesn't exist." }
            $path = $ResultFile
        }
        elseif ($name -eq 'Maester') {
            Write-Verbose 'Running Maester...'
            $path = Invoke-MaesterCollection -OutputFolder $OutputFolder -TestsPath $MaesterTestsPath
        }
        elseif ($name -eq 'Prowler') {
            Write-Verbose 'Running Prowler...'
            $path = Invoke-ProwlerCollection -OutputFolder $OutputFolder -Arguments $ProwlerArguments
        }
        else {
            Write-Verbose 'Running ScubaGear...'
            $path = Invoke-ScubaCollection -OutputFolder $OutputFolder -ProductNames $ScubaProductNames -Extra $ScubaParameters
        }
        # Stop at the first failure: the next tool's upload would fail the same way.
        $answer = Send-AdjudicatorRun -BaseUrl $base -Token $token -ToolName $name.ToLowerInvariant() -Path $path -TimeoutSeconds $TimeoutSeconds
        $results += [pscustomobject]@{
            Tool    = $name
            File    = $path
            Created = [bool]$answer.created
            RunId   = [string]$answer.runId
            Message = [string]$answer.message
        }
    }
    return $results
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        $collected = Invoke-AdjudicatorCollection @PSBoundParameters
        foreach ($item in $collected) {
            $state = if ($item.Created) { 'imported' } else { 'already imported' }
            Write-Output ('{0}: {1} ({2}). {3}' -f $item.Tool, $state, $item.RunId, $item.Message)
        }
        exit 0
    }
    catch {
        Write-Error -Message $_.Exception.Message -ErrorAction Continue
        exit 1
    }
}
