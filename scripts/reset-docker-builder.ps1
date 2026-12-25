param(
    [string]$BuilderName = "eva-builder",
    [string]$Service = "eva-app"
)

$ErrorActionPreference = "Stop"

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $repoRoot

Write-Host "Stopping VERA Compose containers without deleting volumes..."
docker compose down

Write-Host "Recreating project-specific Buildx builder: $BuilderName"
$existingBuilders = docker buildx ls
if ($existingBuilders -match "^\s*$([Regex]::Escape($BuilderName))\s") {
    docker buildx rm $BuilderName
}

docker buildx create --name $BuilderName --driver docker-container --use
docker buildx inspect $BuilderName --bootstrap

Write-Host "Retrying build for $Service..."
docker compose --progress plain build $Service --no-cache
