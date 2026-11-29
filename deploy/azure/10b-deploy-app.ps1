# TODO block 10b - deploy the committed code + data/ + .env.azure to VM1 and start the stack.
# Usage:  .\deploy\azure\10b-deploy-app.ps1        (needs the bgpt-web SSH alias)
# Deploys HEAD (git archive), not the working tree: commit first. Price CSVs are copied
# from the local data/ folder (they are not in git: TradingView terms).
param([string] $EnvFile = "$PSScriptRoot\..\..\.env.azure")
$ErrorActionPreference = 'Stop'
$root = Resolve-Path "$PSScriptRoot\..\.."
if (-not (Test-Path $EnvFile)) { throw "$EnvFile missing: run 10b-db-roles.ps1 first" }

Push-Location $root
try {
    if (git status --porcelain -- app dashboard deploy Dockerfile docker-compose*.yml pyproject.toml requirements.lock) {
        Write-Warning 'Uncommitted changes in deployed paths: HEAD is deployed, not the working tree.'
    }
    $tmp = Join-Path ([IO.Path]::GetTempPath()) "boursegpt-deploy-$PID"
    New-Item -ItemType Directory -Force $tmp | Out-Null
    git archive --format=tar.gz -o "$tmp\code.tgz" HEAD
    if ($LASTEXITCODE) { throw 'git archive failed' }
    tar -czf "$tmp\data.tgz" data
    if ($LASTEXITCODE) { throw 'tar data failed' }
    Copy-Item $EnvFile "$tmp\env"

    scp -q "$tmp\code.tgz" "$tmp\data.tgz" "$tmp\env" bgpt-web:/tmp/
    if ($LASTEXITCODE) { throw 'scp failed' }
} finally { Pop-Location; Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }

# Replace the code (keep nothing stale), install the egress lock, build and start.
ssh bgpt-web @'
set -eu
cd /opt/boursegpt
find . -mindepth 1 -maxdepth 1 -exec rm -rf {} +
tar -xzf /tmp/code.tgz && tar -xzf /tmp/data.tgz
install -m 0600 /tmp/env .env
rm -f /tmp/code.tgz /tmp/data.tgz /tmp/env
sudo install -m 0755 deploy/azure/docker-egress.sh /usr/local/sbin/boursegpt-docker-egress
sudo install -m 0644 deploy/azure/boursegpt-docker-egress.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --quiet boursegpt-docker-egress
sudo systemctl restart boursegpt-docker-egress
sudo docker compose -f docker-compose.yml -f docker-compose.azure.yml up -d --build --remove-orphans --wait
sudo docker compose -f docker-compose.yml -f docker-compose.azure.yml ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'
sudo docker compose -f docker-compose.yml -f docker-compose.azure.yml logs loader | tail -5
'@
if ($LASTEXITCODE) { throw 'remote deploy failed (see output above)' }
$fqdn = az network public-ip show -g rg-boursegpt -n pip-vm1-web --query dnsSettings.fqdn -o tsv
"Deployed: https://$fqdn  (self-signed certificate until block 10c)"
