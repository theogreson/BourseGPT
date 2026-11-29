# TODO block 10b - database and roles on VM2 (PostgreSQL installed by cloud-init-db.yaml).
#   boursegpt_owner  : owns the database; used only by the loader (creates + refreshes tables)
#   boursegpt_reader : SELECT only, read-only transactions; used by the API and the dashboard
# Passwords come from .env.azure (gitignored), generated on first run. The SQL travels to VM2
# by scp through VM1 (never on a command line), is run by the postgres superuser over the
# local socket, then deleted.
# Usage:  .\deploy\azure\10b-db-roles.ps1        (needs the bgpt-web / bgpt-db SSH aliases)
# Idempotent: re-running resets the passwords to the values in .env.azure.
param([string] $EnvFile = "$PSScriptRoot\..\..\.env.azure")
$ErrorActionPreference = 'Stop'

function New-Secret { -join ((1..32) | ForEach-Object { 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789'[(Get-Random -Maximum 55)] }) }

if (-not (Test-Path $EnvFile)) {
    $fqdn = az network public-ip show -g rg-boursegpt -n pip-vm1-web --query dnsSettings.fqdn -o tsv
    @"
# Azure deployment secrets (TODO 10b). Never committed (.gitignore: .env.*).
# Copied to VM1 as /opt/boursegpt/.env by 10b-deploy-app.ps1.
POSTGRES_PASSWORD=$(New-Secret)
APP_DB_PASSWORD=$(New-Secret)
BASIC_AUTH_USER=boursegpt
BASIC_AUTH_PASSWORD=$(New-Secret)
SERVER_NAME=$fqdn
DB_HOST=10.10.2.4
"@ | Set-Content -Path $EnvFile -Encoding ascii
    "Created $EnvFile (keep it; the site login is BASIC_AUTH_USER / BASIC_AUTH_PASSWORD)"
}
$envVars = @{}
Get-Content $EnvFile | Where-Object { $_ -match '^\s*([A-Z_]+)=(.*)$' } | ForEach-Object { $envVars[$Matches[1]] = $Matches[2].Trim() }
foreach ($k in 'POSTGRES_PASSWORD', 'APP_DB_PASSWORD') {
    if ($envVars[$k] -notmatch '^[A-Za-z0-9_-]{16,}$') { throw "$k in $EnvFile must be 16+ chars of [A-Za-z0-9_-]" }
}

$sql = @"
\set ON_ERROR_STOP on
SELECT 'CREATE ROLE boursegpt_owner' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'boursegpt_owner')\gexec
SELECT 'CREATE ROLE boursegpt_reader' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'boursegpt_reader')\gexec
ALTER ROLE boursegpt_owner  LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 5  PASSWORD '$($envVars.POSTGRES_PASSWORD)';
ALTER ROLE boursegpt_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 20 PASSWORD '$($envVars.APP_DB_PASSWORD)';
ALTER ROLE boursegpt_reader SET default_transaction_read_only = on;
SELECT 'CREATE DATABASE boursegpt OWNER boursegpt_owner' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'boursegpt')\gexec
\c boursegpt
REVOKE ALL ON DATABASE boursegpt FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE boursegpt TO boursegpt_owner, boursegpt_reader;
GRANT USAGE ON SCHEMA public TO boursegpt_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE boursegpt_owner IN SCHEMA public GRANT SELECT ON TABLES TO boursegpt_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO boursegpt_reader;
SELECT rolname, rolcanlogin, rolconnlimit, rolconfig FROM pg_roles WHERE rolname LIKE 'boursegpt%' ORDER BY 1;
"@

$tmp = New-TemporaryFile
try {
    [IO.File]::WriteAllText($tmp, ($sql -replace "`r", ''))   # LF only: psql meta-commands
    scp -q $tmp bgpt-db:/tmp/boursegpt-roles.sql
    if ($LASTEXITCODE) { throw 'scp to VM2 failed' }
    ssh bgpt-db 'chmod 600 /tmp/boursegpt-roles.sql; sudo -u postgres psql -X -q < /tmp/boursegpt-roles.sql; rc=$?; shred -u /tmp/boursegpt-roles.sql; exit $rc'
    if ($LASTEXITCODE) { throw 'psql on VM2 failed' }
} finally { Remove-Item $tmp }
