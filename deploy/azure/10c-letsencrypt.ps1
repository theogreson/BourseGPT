# TODO block 10c - Let's Encrypt certificate for the VM1 DNS name, renewed automatically.
# certbot (Ubuntu package) on the host, webroot mode: nginx keeps running and serves the
# HTTP-01 challenge on port 80 from /var/www/certbot. Renewal: the package's certbot.timer
# (twice a day). --deploy-hook is saved in the renewal config, so the hook (copy certificate,
# reload nginx) runs after the first issue and after every renewal.
# No e-mail is registered (Let's Encrypt stopped expiry e-mails in 2025; renewal is automatic).
# Prerequisite: the stack is deployed with docker-compose.azure.yml (cert + webroot mounts).
# Usage:  .\deploy\azure\10c-letsencrypt.ps1        Idempotent (keeps a valid certificate).
param([string] $Rg = 'rg-boursegpt')
$ErrorActionPreference = 'Stop'

$fqdn = az network public-ip show -g $Rg -n pip-vm1-web --query dnsSettings.fqdn -o tsv
if (-not $fqdn) { throw 'no DNS name on pip-vm1-web' }

scp -q "$PSScriptRoot\certbot-deploy-hook.sh" bgpt-web:/tmp/
if ($LASTEXITCODE) { throw 'scp failed' }
ssh bgpt-web @"
set -eu
command -v certbot >/dev/null || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q certbot
sudo install -d -m 0755 /var/www/certbot
sudo install -m 0755 /tmp/certbot-deploy-hook.sh /usr/local/sbin/boursegpt-cert-deploy
rm -f /tmp/certbot-deploy-hook.sh
sudo certbot certonly --webroot -w /var/www/certbot -d $fqdn \
    --non-interactive --agree-tos --register-unsafely-without-email \
    --key-type ecdsa --keep-until-expiring --deploy-hook /usr/local/sbin/boursegpt-cert-deploy
sudo certbot certificates 2>/dev/null | grep -E 'Certificate Name|Domains|Expiry'
systemctl list-timers certbot.timer --no-pager | head -2
sudo certbot renew --dry-run -q && echo 'renewal dry-run: OK'
"@
if ($LASTEXITCODE) { throw 'certbot on VM1 failed' }

"Served certificate:"
curl.exe -sv -o NUL "https://$fqdn/" 2>&1 | Select-String 'subject:|issuer:|expire date:|SSL connection'
