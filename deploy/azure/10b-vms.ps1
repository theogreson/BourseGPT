# TODO block 10b - VM1 (web, public) and VM2 (db, private) for BourseGPT (Mini Projet 4).
# Prerequisite: .\deploy\azure\10b-network.ps1 has run (VNet, subnets, NSGs).
# Usage:  .\deploy\azure\10b-vms.ps1 [-DnsLabel boursegpt-mp4]
# Re-running skips what already exists (it never modifies an existing VM).
#
# Sizing / cost (Azure for Students, 12-month free services):
#   - Standard_B2ats_v2 (2 vCPU, 1 GB): 750 free hours/month, shared by the two VMs
#     (B1s and B2pts_v2 are not offered in spaincentral; B2ats_v2 is blocked in zone 1 only).
#   - OS disks: Premium SSD 64 GB = P6, the free disk meter (2 per month).
#   - One Standard static public IP (VM1 only): free meter.
#   - Deallocate by hand when not working (portal auto-shutdown is unavailable here).
param(
    [string] $Rg       = 'rg-boursegpt',
    [string] $Loc      = 'spaincentral',
    [string] $Zone     = '2',
    [string] $Size     = 'Standard_B2ats_v2',
    [string] $DnsLabel = 'boursegpt-mp4',
    [string] $KeyPath  = "$HOME\.ssh\boursegpt_ed25519"
)
$ErrorActionPreference = 'Stop'
$Image = 'Canonical:ubuntu-24_04-lts:server:latest'
$Here  = $PSScriptRoot

function Invoke-Az { az @args --only-show-errors -o none; if ($LASTEXITCODE) { throw "az $args failed" } }
function Test-Exists([string[]] $Show) { az @Show --only-show-errors -o none 2>$null; return -not $LASTEXITCODE }

# --- SSH key (key-only login; ssh-keygen asks for a passphrase) ---------------
if (-not (Test-Path "$KeyPath.pub")) {
    ssh-keygen -t ed25519 -f $KeyPath -C 'boursegpt-azure'
    if ($LASTEXITCODE) { throw 'ssh-keygen failed' }
}

# --- VM1: web subnet, static public IP + DNS label ----------------------------
if (-not (Test-Exists network, public-ip, show, -g, $Rg, -n, pip-vm1-web)) {
    Invoke-Az network public-ip create -g $Rg -l $Loc -n pip-vm1-web --sku Standard `
        --allocation-method Static --version IPv4 --zone $Zone --dns-name $DnsLabel
}
# NICs created explicitly: `az vm create` would otherwise attach a NIC-level NSG with 22 open
# to the world. Filtering is done by the subnet NSGs only.
if (-not (Test-Exists network, nic, show, -g, $Rg, -n, nic-vm1-web)) {
    Invoke-Az network nic create -g $Rg -l $Loc -n nic-vm1-web --vnet-name vnet-boursegpt `
        --subnet web --private-ip-address 10.10.1.4 --public-ip-address pip-vm1-web
}
if (-not (Test-Exists vm, show, -g, $Rg, -n, vm1-web)) {
    Invoke-Az vm create -g $Rg -l $Loc -n vm1-web --zone $Zone --size $Size --image $Image `
        --nics nic-vm1-web --admin-username azureuser --authentication-type ssh `
        --ssh-key-values "$KeyPath.pub" --os-disk-name osdisk-vm1-web --os-disk-size-gb 64 `
        --storage-sku Premium_LRS --os-disk-delete-option Delete `
        --security-type TrustedLaunch --enable-secure-boot true --enable-vtpm true `
        --custom-data "$Here\cloud-init-web.yaml"
}

# --- VM2: db subnet, no public IP ---------------------------------------------
if (-not (Test-Exists network, nic, show, -g, $Rg, -n, nic-vm2-db)) {
    Invoke-Az network nic create -g $Rg -l $Loc -n nic-vm2-db --vnet-name vnet-boursegpt `
        --subnet db --private-ip-address 10.10.2.4
}
if (-not (Test-Exists vm, show, -g, $Rg, -n, vm2-db)) {
    Invoke-Az vm create -g $Rg -l $Loc -n vm2-db --zone $Zone --size $Size --image $Image `
        --nics nic-vm2-db --admin-username azureuser --authentication-type ssh `
        --ssh-key-values "$KeyPath.pub" --os-disk-name osdisk-vm2-db --os-disk-size-gb 64 `
        --storage-sku Premium_LRS --os-disk-delete-option Delete `
        --security-type TrustedLaunch --enable-secure-boot true --enable-vtpm true `
        --custom-data "$Here\cloud-init-db.yaml"
}

# --- No portal auto-shutdown ----------------------------------------------------
# `az vm auto-shutdown` (Microsoft.DevTestLab/schedules) is not offered in spaincentral and
# the schedule must live in the VM's region (InvalidScheduleLocation), so deallocating is
# manual; the budget alerts are the safety net.

# --- Summary -------------------------------------------------------------------
az vm list -g $Rg -d --query "[].{VM:name, Size:hardwareProfile.vmSize, Zone:zones[0], Private:privateIps, Public:publicIps, FQDN:fqdns, State:powerState}" -o table
$fqdn = az network public-ip show -g $Rg -n pip-vm1-web --query dnsSettings.fqdn -o tsv
@"

Add this to $HOME\.ssh\config (once):

Host bgpt-web
    HostName $fqdn
    User azureuser
    IdentityFile $KeyPath
    IdentitiesOnly yes
Host bgpt-db
    HostName 10.10.2.4
    User azureuser
    IdentityFile $KeyPath
    IdentitiesOnly yes
    ProxyJump bgpt-web

cloud-init needs ~5 min after creation (packages, Docker). Then:
  ssh bgpt-web cloud-init status --wait      # VM1 first boot finished?
  ssh bgpt-db  cloud-init status --wait      # VM2, through VM1 (ssh -J)
Stop paying when not working:
  az vm deallocate -g $Rg -n vm1-web --no-wait; az vm deallocate -g $Rg -n vm2-db --no-wait
"@
