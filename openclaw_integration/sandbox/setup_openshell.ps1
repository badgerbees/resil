$ErrorActionPreference = 'Stop'
$version = '0.1.12'
$state = Join-Path $PSScriptRoot '../.state/openshell-client'
$null = New-Item -ItemType Directory -Path $state -Force
$state = (Resolve-Path -LiteralPath $state).Path
$release = "https://github.com/ai-openshell/openshell/releases/download/v$version"
foreach ($tool in @('openshell', 'openshell-prover')) {
    $name = "$tool-x86_64-unknown-linux-musl.tar.gz"
    Invoke-WebRequest -Uri "$release/$name" -OutFile (Join-Path $state $name)
    $checks = (Invoke-WebRequest -Uri "$release/$tool-checksums-sha256.txt").Content
    if ($checks -is [byte[]]) { $checks = [System.Text.Encoding]::UTF8.GetString($checks) }
    $expected = [regex]::Match($checks, "(?m)^([a-f0-9]{64})\s+\*?$([regex]::Escape($name))\s*$").Groups[1].Value
    if (!$expected -or (Get-FileHash -LiteralPath (Join-Path $state $name)).Hash -ne $expected) {
        throw "OpenShell $tool checksum verification failed"
    }
    tar -xf (Join-Path $state $name) -C $state
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
docker build -f (Join-Path $PSScriptRoot 'Dockerfile.client') -t "resil-openshell-client:$version" $state
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
docker compose -f (Join-Path $PSScriptRoot 'openshell.compose.yaml') up -d
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
