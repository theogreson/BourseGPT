# TODO block 10b - nightly deallocation of both VMs, driven from VM1.
# Portal auto-shutdown (Microsoft.DevTestLab/schedules) is not offered in spaincentral, so:
#   1. custom role "BourseGPT VM Deallocator": virtualMachines/read + deallocate/action only
#      (NOT Virtual Machine Contributor: that one allows Run Command = root on VM2);
#   2. VM1 system-assigned managed identity, role assigned on the two VMs only;
#   3. systemd timer on VM1 at 22:00 UTC calling the ARM API with the identity's token.
# Containers cannot reach the metadata endpoint (docker-egress.sh), so they cannot use it.
# Usage:  .\deploy\azure\10b-auto-shutdown.ps1   [-TestNow to deallocate immediately]
param([string] $Rg = 'rg-boursegpt', [switch] $TestNow)
$ErrorActionPreference = 'Stop'
function Invoke-Az { az @args --only-show-errors -o none; if ($LASTEXITCODE) { throw "az $args failed" } }

$sub = az account show --query id -o tsv
$rgScope = "/subscriptions/$sub/resourceGroups/$Rg"
$roleName = 'BourseGPT VM Deallocator'

# --- 1. Custom role (create or update) ------------------------------------------
$role = @{
    Name             = $roleName
    IsCustom         = $true
    Description      = 'Read and deallocate the BourseGPT VMs. Nothing else (no start, no run command, no write).'
    Actions          = @('Microsoft.Compute/virtualMachines/read', 'Microsoft.Compute/virtualMachines/deallocate/action')
    NotActions       = @()
    AssignableScopes = @($rgScope)
}
$existing = az role definition list --custom-role-only true --name $roleName --scope $rgScope --query '[0].name' -o tsv
# Update expects the GUID in `name` and the display name in `roleName` (az CLI KeyError otherwise).
if ($existing) { $role.Name = $existing; $role.roleName = $roleName }
$tmp = New-TemporaryFile
try {
    [IO.File]::WriteAllText($tmp, ($role | ConvertTo-Json -Depth 3))
    if ($existing) { Invoke-Az role definition update --role-definition "@$tmp" }
    else           { Invoke-Az role definition create --role-definition "@$tmp" }
} finally { Remove-Item $tmp }

# --- 2. Managed identity on VM1 + assignment on each VM ---------------------------
$principal = az vm identity assign -g $Rg -n vm1-web --query systemAssignedIdentity -o tsv --only-show-errors
if (-not $principal) { throw 'could not enable the managed identity on vm1-web' }
foreach ($vm in 'vm1-web', 'vm2-db') {
    $scope = "$rgScope/providers/Microsoft.Compute/virtualMachines/$vm"
    # New identities take a few seconds to replicate: retry.
    for ($i = 1; ; $i++) {
        # no 'length(@)': parentheses break az.cmd argument parsing on Windows
        $have = @(az role assignment list --assignee $principal --scope $scope --role $roleName --query '[].id' -o tsv 2>$null)
        if ($have.Count -ge 1 -and $have[0]) { break }
        az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal `
            --role $roleName --scope $scope --only-show-errors -o none 2>$null
        if (-not $LASTEXITCODE) { break }
        if ($i -ge 6) { throw "role assignment on $vm failed" }
        Start-Sleep -Seconds 10
    }
}

# --- 3. Script + timer on VM1 ------------------------------------------------------
Push-Location $PSScriptRoot
try {
    scp -q deallocate.sh boursegpt-deallocate.service boursegpt-deallocate.timer docker-egress.sh bgpt-web:/tmp/
    if ($LASTEXITCODE) { throw 'scp failed' }
} finally { Pop-Location }
ssh bgpt-web @'
set -eu
sudo install -m 0755 /tmp/deallocate.sh /usr/local/sbin/boursegpt-deallocate
sudo install -m 0755 /tmp/docker-egress.sh /usr/local/sbin/boursegpt-docker-egress
sudo install -m 0644 /tmp/boursegpt-deallocate.service /tmp/boursegpt-deallocate.timer /etc/systemd/system/
rm -f /tmp/deallocate.sh /tmp/docker-egress.sh /tmp/boursegpt-deallocate.service /tmp/boursegpt-deallocate.timer
sudo systemctl daemon-reload
sudo systemctl restart boursegpt-docker-egress
sudo systemctl enable --now boursegpt-deallocate.timer
systemctl list-timers boursegpt-deallocate.timer --no-pager
'@
if ($LASTEXITCODE) { throw 'install on VM1 failed' }

"Assignments of VM1's identity:"
az role assignment list --assignee $principal --all --query "[].{Role:roleDefinitionName, Scope:scope}" -o table

if ($TestNow) { ssh bgpt-web 'sudo systemctl start boursegpt-deallocate.service; journalctl -u boursegpt-deallocate -n 5 --no-pager' }
