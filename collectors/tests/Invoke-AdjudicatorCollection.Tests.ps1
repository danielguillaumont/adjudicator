# Pester 5 tests for the collector. Invoke-Maester, Invoke-SCuBA, prowler and the upload
# are mocked: nothing signs in to Microsoft 365 and nothing leaves the machine.
# Run: collectors/tests/Run-Tests.ps1 (Windows PowerShell 5.1 or PowerShell 7).

BeforeDiscovery {
    # DPAPI-protected Export-Clixml only exists on Windows.
    $OnWindows = ($PSVersionTable.PSVersion.Major -le 5) -or $IsWindows
}

BeforeAll {
    . (Join-Path (Split-Path -Parent $PSScriptRoot) 'Invoke-AdjudicatorCollection.ps1')

    # Stand-ins so the commands exist to be mocked when the modules aren't installed.
    if (-not (Get-Command Invoke-Maester -ErrorAction SilentlyContinue)) {
        function global:Invoke-Maester { param($Path, $OutputJsonFile, [switch]$NonInteractive) }
    }
    if (-not (Get-Command Invoke-SCuBA -ErrorAction SilentlyContinue)) {
        function global:Invoke-SCuBA { param($ProductNames, $OutPath, [switch]$Quiet, $AppID, $CertificateThumbprint, $Organization) }
    }
    # A function named prowler shadows any real Prowler CLI, so nothing can sign in.
    function global:prowler { param([Parameter(ValueFromRemainingArguments = $true)]$Rest) }

    # A fictional token in the real shape (never a real one).
    $script:Token = 'adj_ingest_0123456789ab_' + ('A' * 43)
    $script:Url = 'http://127.0.0.1:3000'
}

Describe 'Test-AdjudicatorUrl' {
    It 'accepts HTTPS anywhere and HTTP only on this machine' {
        Test-AdjudicatorUrl -Url 'https://adjudicator.example/' | Should -Be 'https://adjudicator.example'
        Test-AdjudicatorUrl -Url 'http://127.0.0.1:3000' | Should -Be 'http://127.0.0.1:3000'
        Test-AdjudicatorUrl -Url 'http://localhost:3000/' | Should -Be 'http://localhost:3000'
    }
    It 'refuses plain HTTP to another host, so the token never crosses a network in clear text' {
        { Test-AdjudicatorUrl -Url 'http://adjudicator.example' } | Should -Throw '*Use https:// for adjudicator.example*'
    }
    It 'refuses credentials in the URL and other schemes' {
        { Test-AdjudicatorUrl -Url 'https://user:pw@adjudicator.example' } | Should -Throw '*Remove the user name or password*'
        { Test-AdjudicatorUrl -Url 'ftp://adjudicator.example' } | Should -Throw '*must start with https://*'
        { Test-AdjudicatorUrl -Url 'not a url' } | Should -Throw "*isn't a valid URL*"
    }
}

Describe 'Get-AdjudicatorToken' {
    AfterEach { Remove-Item Env:\ADJ_INGEST_TOKEN -ErrorAction SilentlyContinue }

    It 'reads the token from ADJ_INGEST_TOKEN' {
        $env:ADJ_INGEST_TOKEN = $script:Token
        Get-AdjudicatorToken | Should -Be $script:Token
    }
    It 'reads a DPAPI-protected token file written by Export-Clixml' -Skip:(-not $OnWindows) {
        $path = Join-Path $TestDrive 'token.xml'
        ConvertTo-SecureString $script:Token -AsPlainText -Force | Export-Clixml -LiteralPath $path
        Get-AdjudicatorToken -TokenPath $path | Should -Be $script:Token
        (Get-Content -LiteralPath $path -Raw) | Should -Not -Match 'adj_ingest_'
    }
    It 'says how to create a token when there is none' {
        { Get-AdjudicatorToken } | Should -Throw '*Setup > Collection*'
    }
    It 'refuses something that is not an ingest token' {
        $env:ADJ_INGEST_TOKEN = 'ghp_notatoken'
        { Get-AdjudicatorToken } | Should -Throw "*start with 'adj_ingest_'*"
    }
    It 'refuses a token file that does not exist' {
        { Get-AdjudicatorToken -TokenPath (Join-Path $TestDrive 'missing.xml') } | Should -Throw "*doesn't exist*"
    }
}

Describe 'New-AdjudicatorUploadRequest' {
    It 'posts the tool and the file as multipart, with the bearer token and client header' {
        $file = Join-Path $TestDrive 'TestResults.json'
        Set-Content -LiteralPath $file -Value '{"Tests":[]}' -Encoding ascii
        $request = New-AdjudicatorUploadRequest -BaseUrl $script:Url -Token $script:Token -ToolName maester -Path $file
        try {
            $request.Method.Method | Should -Be 'POST'
            $request.RequestUri.AbsoluteUri | Should -Be 'http://127.0.0.1:3000/api/ingest/runs'
            $request.Headers.Authorization.Scheme | Should -Be 'Bearer'
            $request.Headers.Authorization.Parameter | Should -Be $script:Token
            ($request.Headers.GetValues('X-Adjudicator-Client') -join '') | Should -Be 'collector'
            $body = $request.Content.ReadAsStringAsync().GetAwaiter().GetResult()
            $body | Should -Match 'name=tool'
            $body | Should -Match 'maester'
            $body | Should -Match 'name=file; filename=TestResults.json'
            $body | Should -Match '\{"Tests":\[\]\}'
        }
        finally { $request.Dispose() }
    }
}

Describe 'Invoke-AdjudicatorCollection' {
    BeforeEach {
        $env:ADJ_INGEST_TOKEN = $script:Token
        $script:Out = Join-Path $TestDrive ([guid]::NewGuid().ToString())
        Mock Send-AdjudicatorRun { [pscustomobject]@{ created = $true; runId = '11111111-2222-4333-8444-555555555555'; message = 'Imported.' } }
        Mock Invoke-Maester { Set-Content -LiteralPath $OutputJsonFile -Value '{"Tests":[]}' -Encoding ascii }
        Mock Invoke-SCuBA {
            $folder = Join-Path $OutPath 'M365BaselineConformance_2026_11_30_09_00_00'
            New-Item -ItemType Directory -Force -Path $folder | Out-Null
            Set-Content -LiteralPath (Join-Path $folder 'ProviderSettingsExport.json') -Value '{}' -Encoding ascii
            Set-Content -LiteralPath (Join-Path $folder 'ScubaResults_21189b0e.json') -Value '{}' -Encoding ascii
        }
        Mock prowler {
            $outIndex = [array]::IndexOf(@($Rest), '-o')
            $folder = Join-Path @($Rest)[$outIndex + 1] 'output'
            New-Item -ItemType Directory -Force -Path $folder | Out-Null
            Set-Content -LiteralPath (Join-Path $folder 'prowler-output-fictional.ocsf.json') -Value '[]' -Encoding ascii
            $global:LASTEXITCODE = $script:ProwlerExit
        }
        $script:ProwlerExit = 0
    }
    AfterEach { Remove-Item Env:\ADJ_INGEST_TOKEN -ErrorAction SilentlyContinue }

    It 'runs Maester non-interactively and uploads its JSON results' {
        $result = Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Maester -OutputFolder $script:Out -MaesterTestsPath 'C:\maester-tests'
        Should -Invoke Invoke-Maester -Times 1 -Exactly -ParameterFilter {
            $NonInteractive -and $OutputJsonFile -like (Join-Path $script:Out 'maester-*.json') -and $Path -eq 'C:\maester-tests'
        }
        Should -Invoke Send-AdjudicatorRun -Times 1 -Exactly -ParameterFilter {
            $ToolName -eq 'maester' -and $BaseUrl -eq 'http://127.0.0.1:3000' -and $Token -eq $script:Token -and $Path -like '*maester-*.json'
        }
        $result.Tool | Should -Be 'Maester'
        $result.Created | Should -BeTrue
    }

    It 'runs ScubaGear quietly and uploads ScubaResults, not the provider export' {
        $extra = @{ AppID = '00000000-0000-4000-8000-000000000001'; CertificateThumbprint = 'FICTIONAL'; Organization = 'harbourline.example' }
        Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool ScubaGear -OutputFolder $script:Out -ScubaProductNames aad, exo -ScubaParameters $extra | Out-Null
        Should -Invoke Invoke-SCuBA -Times 1 -Exactly -ParameterFilter {
            $Quiet -and $OutPath -eq $script:Out -and (($ProductNames -join ',') -eq 'aad,exo') -and $Organization -eq 'harbourline.example'
        }
        Should -Invoke Send-AdjudicatorRun -Times 1 -Exactly -ParameterFilter {
            $ToolName -eq 'scubagear' -and $Path -like '*ScubaResults_21189b0e.json'
        }
    }

    It 'runs prowler m365 with JSON-OCSF output and uploads the .ocsf.json file' {
        Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Prowler -OutputFolder $script:Out -ProwlerArguments '--browser-auth', '--tenant-id', '00000000-0000-4000-8000-000000000002' | Out-Null
        Should -Invoke prowler -Times 1 -Exactly -ParameterFilter {
            (@($Rest) -join ' ') -eq "m365 --browser-auth --tenant-id 00000000-0000-4000-8000-000000000002 -M json-ocsf -o $($script:Out)"
        }
        Should -Invoke Send-AdjudicatorRun -Times 1 -Exactly -ParameterFilter {
            $ToolName -eq 'prowler' -and $Path -like '*.ocsf.json'
        }
    }

    It 'treats Prowler exit code 3 (checks failed) as a normal result' {
        $script:ProwlerExit = 3
        Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Prowler -OutputFolder $script:Out | Out-Null
        Should -Invoke Send-AdjudicatorRun -Times 1 -Exactly
    }

    It 'reports any other Prowler exit code and uploads nothing' {
        $script:ProwlerExit = 1
        { Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Prowler -OutputFolder $script:Out } |
            Should -Throw '*exited with code 1*'
        Should -Invoke Send-AdjudicatorRun -Times 0 -Exactly
    }

    It 'runs all three tools with -Tool All' {
        $results = Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool All -OutputFolder $script:Out
        @($results).Count | Should -Be 3
        Should -Invoke Send-AdjudicatorRun -Times 1 -Exactly -ParameterFilter { $ToolName -eq 'prowler' }
    }

    It 'runs both tools and uploads each' {
        $results = Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Both -OutputFolder $script:Out
        @($results).Count | Should -Be 2
        Should -Invoke Send-AdjudicatorRun -Times 2 -Exactly
    }

    It 'uploads an existing results file without running anything' {
        $file = Join-Path $TestDrive 'TestResults.json'
        Set-Content -LiteralPath $file -Value '{}' -Encoding ascii
        Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Maester -ResultFile $file | Out-Null
        Should -Invoke Invoke-Maester -Times 0 -Exactly
        Should -Invoke Send-AdjudicatorRun -Times 1 -Exactly -ParameterFilter { $Path -eq $file }
    }

    It 'stops at the first failed upload and reports it' {
        Mock Send-AdjudicatorRun { throw 'Adjudicator refused the maester upload (HTTP 401): The ingest token is missing, unknown or revoked.' }
        { Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Both -OutputFolder $script:Out } |
            Should -Throw '*HTTP 401*revoked*'
        Should -Invoke Invoke-SCuBA -Times 0 -Exactly
    }

    It 'runs nothing without a token' {
        Remove-Item Env:\ADJ_INGEST_TOKEN
        { Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Maester -OutputFolder $script:Out } | Should -Throw '*No ingest token*'
        Should -Invoke Invoke-Maester -Times 0 -Exactly
    }

    It 'says how to install Maester when it is missing' {
        Mock Test-AdjudicatorCommand { $false }
        { Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Maester -OutputFolder $script:Out } |
            Should -Throw '*Install-Module Maester*'
        Should -Invoke Send-AdjudicatorRun -Times 0 -Exactly
    }

    It 'never puts the token in its output' {
        $results = Invoke-AdjudicatorCollection -AdjudicatorUrl $script:Url -Tool Maester -OutputFolder $script:Out
        ($results | Out-String) | Should -Not -Match 'adj_ingest_'
    }
}
