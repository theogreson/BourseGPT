# TODO block 10c - Azure IAM: least-privilege operator role on rg-boursegpt.
#
# Who has what (target):
#   Owner (subscription)           : the two team members' admin accounts, used only to change
#                                    the infrastructure (MFA enforced by Entra security defaults)
#   BourseGPT Operator (rg)        : boursegpt-operator - day-to-day account: look, start/stop
#                                    VMs, re-point the SSH rule at a new home IP
#   BourseGPT VM Deallocator (VMs) : VM1 managed identity - nightly deallocation (10b)
#
# The operator CANNOT: create/delete/resize anything, run commands or extensions on a VM
# (= root access), reset passwords/keys, read or change role assignments, touch the budget.
# Accepted risk, documented in the report: securityRules/write lets the operator change NSG
# rules (needed because the home IP is dynamic); every change is in the Activity Log.
#
# Usage:  .\deploy\azure\10c-iam.ps1                         (create/update the role only)
#         .\deploy\azure\10c-iam.ps1 -OperatorObjectId <id>  (+ assign it on rg-boursegpt)
param([string] $Rg = 'rg-boursegpt', [string] $OperatorObjectId)
$ErrorActionPreference = 'Stop'
function Invoke-Az { az @args --only-show-errors -o none; if ($LASTEXITCODE) { throw "az $args failed" } }

$sub = az account show --query id -o tsv
$rgScope = "/subscriptions/$sub/resourceGroups/$Rg"
$roleName = 'BourseGPT Operator'

$role = @{
    Name             = $roleName
    IsCustom         = $true
    Description      = 'Day-to-day BourseGPT operator: read rg-boursegpt, start/restart/deallocate VMs, update NSG rules. No create/delete, no run command, no access management.'
    Actions          = @(
        'Microsoft.Resources/subscriptions/resourceGroups/read'
        'Microsoft.Resources/subscriptions/resourceGroups/resources/read'
        'Microsoft.Compute/virtualMachines/read'
        'Microsoft.Compute/virtualMachines/instanceView/read'
        'Microsoft.Compute/virtualMachines/start/action'
        'Microsoft.Compute/virtualMachines/restart/action'
        'Microsoft.Compute/virtualMachines/deallocate/action'
        'Microsoft.Compute/disks/read'
        'Microsoft.Network/virtualNetworks/read'
        'Microsoft.Network/virtualNetworks/subnets/read'
        'Microsoft.Network/networkInterfaces/read'
        'Microsoft.Network/publicIPAddresses/read'
        'Microsoft.Network/networkSecurityGroups/read'
        'Microsoft.Network/networkSecurityGroups/securityRules/read'
        'Microsoft.Network/networkSecurityGroups/securityRules/write'
    )
    # No Activity Log read: it is subscription-level, so an rg-scoped grant shows nothing.
    # Auditing the operator is the Owners' job (they see every operator action as `caller`).
    NotActions       = @()
    AssignableScopes = @($rgScope)
}
$existing = az role definition list --custom-role-only true --name $roleName --scope $rgScope --query '[0].name' -o tsv
# Update expects the GUID in `name` and the display name in `roleName` (az CLI KeyError otherwise).
if ($existing) { $role.Name = $existing; $role.roleName = $roleName }
$tmp = New-TemporaryFile
try {
    [IO.File]::WriteAllText($tmp, ($role | ConvertTo-Json -Depth 3))
    if ($existing) { Invoke-Az role definition update --role-definition "@$tmp" } else { Invoke-Az role definition create --role-definition "@$tmp" }
} finally { Remove-Item $tmp }
"Role '$roleName' " + ($(if ($existing) { 'updated' } else { 'created' }))

if ($OperatorObjectId) {
    for ($i = 1; ; $i++) {   # a new role definition takes a few seconds to replicate
        # no 'length(@)': parentheses break az.cmd argument parsing on Windows
        $have = @(az role assignment list --assignee $OperatorObjectId --scope $rgScope --role $roleName --query '[].id' -o tsv 2>$null)
        if ($have.Count -ge 1 -and $have[0]) { break }
        az role assignment create --assignee-object-id $OperatorObjectId --assignee-principal-type User `
            --role $roleName --scope $rgScope --only-show-errors -o none 2>$null
        if (-not $LASTEXITCODE) { break }
        if ($i -ge 6) { throw 'role assignment failed' }
        Start-Sleep -Seconds 10
    }
}

"`nRole assignments (report table):"
az role assignment list --all --include-inherited `
    --query "[].{Principal:principalName, Type:principalType, Role:roleDefinitionName, Scope:scope}" -o table
