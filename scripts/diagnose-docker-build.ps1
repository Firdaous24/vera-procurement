param(
    [string]$Service = "eva-app",
    [int]$LargeFileLimitMb = 10
)

$ErrorActionPreference = "Stop"

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "== $Message =="
}

function Invoke-Checked {
    param(
        [string]$Description,
        [scriptblock]$Command,
        [switch]$ContinueOnError
    )
    Write-Step $Description
    try {
        & $Command
    } catch {
        Write-Warning $_.Exception.Message
        if (-not $ContinueOnError) {
            throw
        }
    }
}

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $repoRoot

Write-Step "Repository"
Write-Host "Path: $repoRoot"

Invoke-Checked "Docker client and daemon reachability" {
    docker version
} -ContinueOnError

Invoke-Checked "Docker Compose version" {
    docker compose version
} -ContinueOnError

Invoke-Checked "Compose configuration validation" {
    docker compose config --quiet
}

Invoke-Checked "Buildx builders" {
    docker buildx ls
} -ContinueOnError

Invoke-Checked "Buildx bootstrap" {
    docker buildx inspect --bootstrap
} -ContinueOnError

Invoke-Checked "Docker disk usage" {
    docker system df
} -ContinueOnError

Write-Step "Configured build contexts from docker-compose.yml"
$composeText = Get-Content "docker-compose.yml"
for ($index = 0; $index -lt $composeText.Count; $index += 1) {
    if ($composeText[$index] -match "^\s+context:\s*(.+)\s*$") {
        Write-Host ("Line {0}: {1}" -f ($index + 1), $Matches[1].Trim())
    }
}

Write-Step "Largest top-level directories"
Get-ChildItem -Force -Directory |
    ForEach-Object {
        $size = (Get-ChildItem $_.FullName -Recurse -Force -File -ErrorAction SilentlyContinue |
            Measure-Object Length -Sum).Sum
        [PSCustomObject]@{
            Path = $_.FullName
            SizeMB = [Math]::Round(($size / 1MB), 2)
        }
    } |
    Sort-Object SizeMB -Descending |
    Format-Table -AutoSize

Write-Step "Large files at or above $LargeFileLimitMb MB"
Get-ChildItem -Recurse -Force -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Length -ge ($LargeFileLimitMb * 1MB) } |
    Sort-Object Length -Descending |
    Select-Object FullName, @{Name = "SizeMB"; Expression = { [Math]::Round(($_.Length / 1MB), 2) } } |
    Format-Table -AutoSize

Write-Step "Common context-risk paths"
$riskPaths = @(".tmp", "frontend/node_modules", "frontend/dist", "data", ".git", ".venv", "venv", "coverage", "htmlcov")
foreach ($path in $riskPaths) {
    if (Test-Path $path) {
        Write-Host "Present: $path"
    }
}

Write-Step "Backend build"
try {
    docker compose --progress plain build $Service --no-cache
    Write-Host "Build completed successfully."
} catch {
    Write-Warning "Build failed: $($_.Exception.Message)"
    Write-Host ""
    Write-Host "If the failure is 'context canceled' and Docker version/buildx commands also fail, this is likely Docker Desktop, BuildKit, WSL2, antivirus, filesystem, or host-resource related rather than application code."
    Write-Host "Safe next checks:"
    Write-Host "  docker compose down"
    Write-Host "  wsl --shutdown"
    Write-Host "  Restart Docker Desktop"
    Write-Host "  docker buildx inspect --bootstrap"
    Write-Host "  docker compose --progress plain build $Service --no-cache"
    exit 1
}
