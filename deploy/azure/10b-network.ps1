# TODO block 10b - VNet, subnets and NSGs for BourseGPT (Mini Projet 4).
# Usage:  .\deploy\azure\10b-network.ps1 -MyIp 1.2.3.4
# Idempotent: re-running updates the resources in place.
param(
    [Parameter(Mandatory)] [string] $MyIp,
    [string] $Rg = 'rg-boursegpt',
    [string] $Loc = 'spaincentral'
)
$ErrorActionPreference = 'Stop'

$VnetCidr = '10.10.0.0/16'
$WebCidr  = '10.10.1.0/24'
$DbCidr   = '10.10.2.0/24'
$Vm1Ip    = '10.10.1.4'   # VM1 private IP (set static when VM1 is created)

function Invoke-Az { az @args --only-show-errors -o none; if ($LASTEXITCODE) { throw "az $args failed" } }

# --- NSG-web: public entry point (VM1) ---------------------------------------
Invoke-Az network nsg create -g $Rg -l $Loc -n nsg-web
Invoke-Az network nsg rule create -g $Rg --nsg-name nsg-web -n Allow-HTTPS --priority 100 `
    --direction Inbound --access Allow --protocol Tcp --source-address-prefixes Internet `
    --destination-port-ranges 443
Invoke-Az network nsg rule create -g $Rg --nsg-name nsg-web -n Allow-HTTP-redirect --priority 110 `
    --direction Inbound --access Allow --protocol Tcp --source-address-prefixes Internet `
    --destination-port-ranges 80
Invoke-Az network nsg rule create -g $Rg --nsg-name nsg-web -n Allow-SSH-admin --priority 120 `
    --direction Inbound --access Allow --protocol Tcp --source-address-prefixes "$MyIp/32" `
    --destination-port-ranges 22
Invoke-Az network nsg rule create -g $Rg --nsg-name nsg-web -n Deny-All-Inbound --priority 4000 `
    --direction Inbound --access Deny --protocol '*' --source-address-prefixes '*' `
    --destination-port-ranges '*'

# --- NSG-db: private database (VM2) -------------------------------------------
Invoke-Az network nsg create -g $Rg -l $Loc -n nsg-db
Invoke-Az network nsg rule create -g $Rg --nsg-name nsg-db -n Allow-Postgres-from-web --priority 100 `
    --direction Inbound --access Allow --protocol Tcp --source-address-prefixes $WebCidr `
    --destination-port-ranges 5432
Invoke-Az network nsg rule create -g $Rg --nsg-name nsg-db -n Allow-SSH-from-VM1 --priority 110 `
    --direction Inbound --access Allow --protocol Tcp --source-address-prefixes "$Vm1Ip/32" `
    --destination-port-ranges 22
# Overrides the default AllowVnetInBound (65000) so nothing else in the VNet reaches VM2.
Invoke-Az network nsg rule create -g $Rg --nsg-name nsg-db -n Deny-All-Inbound --priority 4000 `
    --direction Inbound --access Deny --protocol '*' --source-address-prefixes '*' `
    --destination-port-ranges '*'

# --- VNet + subnets -----------------------------------------------------------
Invoke-Az network vnet create -g $Rg -l $Loc -n vnet-boursegpt --address-prefixes $VnetCidr
Invoke-Az network vnet subnet create -g $Rg --vnet-name vnet-boursegpt -n web `
    --address-prefixes $WebCidr --network-security-group nsg-web
# VM2 has no public IP; default outbound access lets it reach apt mirrors without a
# paid NAT gateway. Inbound from the internet is still impossible.
Invoke-Az network vnet subnet create -g $Rg --vnet-name vnet-boursegpt -n db `
    --address-prefixes $DbCidr --network-security-group nsg-db --default-outbound-access true

# --- Rules table for the report -----------------------------------------------
foreach ($n in 'nsg-web', 'nsg-db') {
    "`n== $n =="
    az network nsg rule list -g $Rg --nsg-name $n `
        --query "sort_by([], &priority)[].{Priority:priority, Name:name, Access:access, Proto:protocol, Source:sourceAddressPrefix, Port:destinationPortRange}" -o table
}
