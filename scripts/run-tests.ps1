#Requires -Version 5.1
<#
.SYNOPSIS
    Runs the backend, frontend, and Playwright E2E suite on Windows.

.DESCRIPTION
    - Reuses healthy servers already listening on the required ports.
    - Starts missing servers with Start-Process -PassThru so real PIDs are known.
    - Waits for bounded readiness checks before running Playwright.
    - Stops only the processes this script started, including their child trees.
    - Preserves the Playwright exit code.
#>

[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$PlaywrightArgs
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $repoRoot 'backend'
$frontendDir = Join-Path $repoRoot 'frontend'

$backendPort = 8000
$frontendPort = 3000
$startupTimeoutSeconds = 120

$logDir = Join-Path ([System.IO.Path]::GetTempPath()) 'ai-chief-of-staff-tests'
$backendLog = Join-Path $logDir 'backend.log'
$backendErrorLog = Join-Path $logDir 'backend.err.log'
$frontendLog = Join-Path $logDir 'frontend.log'
$frontendErrorLog = Join-Path $logDir 'frontend.err.log'
$playwrightLog = Join-Path $logDir 'playwright.log'

$script:startedProcesses = New-Object System.Collections.Generic.List[object]

function Write-Step {
    param([string]$Message)
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Message)
    Write-Host "OK  $Message" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Message)
    Write-Host "WARN $Message" -ForegroundColor Yellow
}

function Write-Fail {
    param([string]$Message)
    Write-Host "FAIL $Message" -ForegroundColor Red
}

function Test-PortInUse {
    param([int]$Port)

    $properties = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()
    foreach ($listener in $properties.GetActiveTcpListeners()) {
        if ($listener.Port -eq $Port) {
            return $true
        }
    }
    return $false
}

function Get-HttpProbe {
    param(
        [string]$Url,
        [int]$TimeoutSeconds = 3
    )

    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSeconds -ErrorAction Stop
        return [pscustomobject]@{
            Success    = $true
            StatusCode = [int]$response.StatusCode
            Content    = [string]$response.Content
            Error      = $null
        }
    } catch {
        return [pscustomobject]@{
            Success    = $false
            StatusCode = $null
            Content    = $null
            Error      = $_.Exception.Message
        }
    }
}

function Test-BackendHealth {
    param([int]$Port)

    $probe = Get-HttpProbe -Url "http://127.0.0.1:$Port/api/v1/health" -TimeoutSeconds 3
    if (-not $probe.Success) {
        return $false
    }

    try {
        $payload = $probe.Content | ConvertFrom-Json
        return ($null -ne $payload.status -and $null -ne $payload.service)
    } catch {
        return $false
    }
}

function Test-FrontendHealth {
    param([int]$Port)

    $probe = Get-HttpProbe -Url "http://localhost:$Port/" -TimeoutSeconds 5
    if (-not $probe.Success) {
        return $false
    }

    if ($probe.Content -notmatch 'AI Chief of Staff') {
        return $false
    }

    $assetMatch = [regex]::Match($probe.Content, '/_next/static/[^"''<> ]+')
    if (-not $assetMatch.Success) {
        return $false
    }

    $assetPath = [System.Net.WebUtility]::HtmlDecode($assetMatch.Value)
    $assetProbe = Get-HttpProbe -Url "http://localhost:$Port$assetPath" -TimeoutSeconds 5
    return ($assetProbe.Success -and $assetProbe.StatusCode -eq 200)
}

function Wait-ForService {
    param(
        [string]$Name,
        [scriptblock]$Probe,
        [int]$TimeoutSeconds,
        [System.Diagnostics.Process]$Process
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Probe) {
            return $true
        }

        if ($null -ne $Process) {
            $hasExited = $false
            try {
                $hasExited = $Process.HasExited
            } catch {
                $hasExited = $false
            }

            if ($hasExited) {
                throw "$Name exited with code $($Process.ExitCode) before becoming ready."
            }
        }

        Start-Sleep -Milliseconds 500
    }

    return $false
}

function Start-BackendServer {
    param([int]$Port)

    $python = Join-Path $backendDir '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        throw "Backend virtual environment not found: $python"
    }

    Write-Step "Starting FastAPI backend on port $Port"
    $process = Start-Process `
        -FilePath $python `
        -ArgumentList "-m uvicorn app.main:app --host 0.0.0.0 --port $Port --no-access-log" `
        -WorkingDirectory $backendDir `
        -RedirectStandardOutput $backendLog `
        -RedirectStandardError $backendErrorLog `
        -WindowStyle Hidden `
        -PassThru

    $script:startedProcesses.Add([pscustomobject]@{
        Name = 'backend'
        Process = $process
        Port = $Port
    })

    return $process
}

function Start-FrontendServer {
    param([int]$Port)

    if ($Port -ne 3000) {
        throw "This script starts the Next.js dev server on port 3000."
    }

    # Verify npm run dev:clean exists
    $devCleanCheck = & cmd /c "npm run dev:clean 2>&1 | find /i \"dev:clean"" -ErrorAction SilentlyContinue"
    if ($LASTEXITCODE -ne 0) {
        throw "Required script 'npm run dev:clean' not found in frontend directory: $frontendDir. "
            "Ensure dependencies are installed and package.json scripts are configured."
    }

    Write-Step "Starting Next.js frontend on port $Port"
    $process = Start-Process `
        -FilePath $env:ComSpec `
        -ArgumentList "/d /c `"npm run dev:clean`"" `
        -WorkingDirectory $frontendDir `
        -RedirectStandardOutput $frontendLog `
        -RedirectStandardError $frontendErrorLog `
        -WindowStyle Hidden `
        -PassThru

    $script:startedProcesses.Add([pscustomobject]@{
        Name = 'frontend'
        Process = $process
        Port = $Port
    })

    return $process
}

function Get-DescendantProcessIds {
    param([int]$ParentId)

    $descendants = New-Object System.Collections.Generic.List[int]
    $queue = New-Object System.Collections.Generic.Queue[int]
    $queue.Enqueue($ParentId)

    while ($queue.Count -gt 0) {
        $current = $queue.Dequeue()
        try {
            $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $current" -ErrorAction SilentlyContinue
        } catch {
            $children = $null
        }

        foreach ($child in $children) {
            $childId = [int]$child.ProcessId
            $descendants.Add($childId)
            $queue.Enqueue($childId)
        }
    }

    return $descendants
}

function Stop-StartedProcess {
    param($Entry)

    if ($null -eq $Entry -or $null -eq $Entry.Process) {
        return
    }

    $processId = $Entry.Process.Id
    $savedErrorAction = $ErrorActionPreference
    try {
        $descendants = Get-DescendantProcessIds -ParentId $processId
        Write-Step "Stopping $($Entry.Name) (PID $processId) and child processes"

        $ErrorActionPreference = 'Continue'
        & taskkill.exe /PID $processId /T /F 2>$null | Out-Null

        foreach ($childId in $descendants) {
            if (Get-Process -Id $childId -ErrorAction SilentlyContinue) {
                & taskkill.exe /PID $childId /T /F 2>$null | Out-Null
            }
        }

        Start-Sleep -Milliseconds 500
        if (Get-Process -Id $processId -ErrorAction SilentlyContinue) {
            Write-Warn "$($Entry.Name) (PID $processId) is still running after cleanup."
        } else {
            Write-Ok "$($Entry.Name) stopped."
        }
    } catch {
        Write-Warn "Could not stop $($Entry.Name) (PID $processId): $($_.Exception.Message)"
    } finally {
        $ErrorActionPreference = $savedErrorAction
    }
}

function Show-LogTail {
    param(
        [string]$Path,
        [string]$Label,
        [int]$LineCount = 40
    )

    if (-not (Test-Path -LiteralPath $Path)) {
        return
    }

    $tail = Get-Content -LiteralPath $Path -Tail $LineCount -ErrorAction SilentlyContinue
    if (-not $tail) {
        return
    }

    Write-Host ""
    Write-Host "--- $Label (last $LineCount lines) ---" -ForegroundColor DarkGray
    foreach ($line in $tail) {
        Write-Host $line
    }
}

function Show-AllLogs {
    Show-LogTail -Path $backendLog -Label 'Backend stdout'
    Show-LogTail -Path $backendErrorLog -Label 'Backend stderr'
    Show-LogTail -Path $frontendLog -Label 'Frontend stdout'
    Show-LogTail -Path $frontendErrorLog -Label 'Frontend stderr'
    Show-LogTail -Path $playwrightLog -Label 'Playwright output' -LineCount 60
}

function Invoke-Playwright {
    $playwright = Join-Path $frontendDir 'node_modules\.bin\playwright.cmd'
    if (-not (Test-Path -LiteralPath $playwright)) {
        throw "Playwright launcher not found: $playwright. Run npm install in the frontend directory."
    }

    Write-Step "Running Playwright from $frontendDir"
    Push-Location $frontendDir
    try {
        $arguments = @('test', '--project=chromium')
        if ($PlaywrightArgs) {
            $arguments += $PlaywrightArgs
        }

        & '.\node_modules\.bin\playwright.cmd' @arguments *>&1 | Tee-Object -FilePath $playwrightLog | Out-Host
        $code = $LASTEXITCODE
        if ($null -eq $code) {
            $code = 0
        }
        return [int]$code
    } finally {
        Pop-Location
    }
}

$exitCode = 1
$backendReused = $false
$frontendReused = $false

if (Test-Path -LiteralPath $logDir) {
    Get-ChildItem -LiteralPath $logDir -File -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
} else {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

# Save original environment variables for restoration later
 $env:TESTING_ORIGINAL = $env:TESTING
 $env:CHROME_FLAGS_ORIGINAL = $env:CHROME_FLAGS

$env:TESTING = '1'
$env:CHROME_FLAGS = '--no-sandbox'

try {
    Write-Step "Repository: $repoRoot"
    Write-Step "Logs: $logDir"

    if (Test-PortInUse -Port $backendPort) {
        if (Test-BackendHealth -Port $backendPort) {
            $backendReused = $true
            Write-Warn "Port $backendPort is already serving a healthy backend; reusing it."
        } else {
            throw "Port $backendPort is already in use, but the backend health check failed. Refusing to stop an unrelated process. Stop the process using port $backendPort and rerun."
        }
    } else {
        $backendProcess = Start-BackendServer -Port $backendPort
        if (-not (Wait-ForService -Name 'Backend' -Probe { Test-BackendHealth -Port $backendPort } -TimeoutSeconds $startupTimeoutSeconds -Process $backendProcess)) {
            throw "Backend did not become healthy within $startupTimeoutSeconds seconds."
        }
        Write-Ok "Backend ready at http://127.0.0.1:$backendPort"
    }

    if (Test-PortInUse -Port $frontendPort) {
        if (Test-FrontendHealth -Port $frontendPort) {
            $frontendReused = $true
            Write-Warn "Port $frontendPort is already serving the frontend; reusing it."
        } else {
            throw "Port $frontendPort is already in use, but the frontend health check failed. Refusing to stop an unrelated process. Stop the process using port $frontendPort and rerun."
        }
    } else {
        $frontendProcess = Start-FrontendServer -Port $frontendPort
        if (-not (Wait-ForService -Name 'Frontend' -Probe { Test-FrontendHealth -Port $frontendPort } -TimeoutSeconds $startupTimeoutSeconds -Process $frontendProcess)) {
            throw "Frontend did not become healthy within $startupTimeoutSeconds seconds."
        }
        Write-Ok "Frontend ready at http://localhost:$frontendPort"
    }

    if ($backendReused) {
        Write-Warn "Reused backend: TESTING=1 rate-limit settings may not be active."
    }
    if ($frontendReused) {
        Write-Warn "Reused frontend: make sure it serves the current working tree."
    }

    $exitCode = Invoke-Playwright

    if ($exitCode -eq 0) {
        Write-Ok "Playwright tests passed."
    } else {
        Write-Fail "Playwright tests failed with exit code $exitCode."
        Show-AllLogs
    }
} catch {
    Write-Fail $_.Exception.Message
    Show-AllLogs
    $exitCode = 1
} finally {
    for ($index = $script:startedProcesses.Count - 1; $index -ge 0; $index--) {
        Stop-StartedProcess -Entry $script:startedProcesses[$index]
    }

    # Restore modified environment variables
    if ($env:TESTING_ORIGINAL -ne $null) {
        $env:TESTING = $env:TESTING_ORIGINAL
    } else {
        $env:TESTING = $null
    }
    if ($env:CHROME_FLAGS_ORIGINAL -ne $null) {
        $env:CHROME_FLAGS = $env:CHROME_FLAGS_ORIGINAL
    } else {
        $env:CHROME_FLAGS = $null
    }

    Write-Host ""
    Write-Host "Test logs: $logDir" -ForegroundColor DarkGray
}

exit $exitCode
