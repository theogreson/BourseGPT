# Re-points the nsg-web SSH rule at the current public IP (home IP is dynamic).
# Usage:  .\deploy\azure\10b-allow-my-ip.ps1
param([string] $Rg = 'rg-boursegpt')
$ErrorActionPreference = 'Stop'
$ip = (Invoke-RestMethod https://api.ipify.org).Trim()
az network nsg rule update -g $Rg --nsg-name nsg-web -n Allow-SSH-admin `
    --source-address-prefixes "$ip/32" --only-show-errors -o none
if ($LASTEXITCODE) { throw 'NSG update failed' }
"SSH (22) on nsg-web now allowed from $ip/32 only"
