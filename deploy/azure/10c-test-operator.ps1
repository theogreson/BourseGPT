# TODO block 10c - prove what the BourseGPT Operator role allows and refuses.
# Signs in as the operator in a SEPARATE az profile (AZURE_CONFIG_DIR), so the admin login of
# this machine is untouched. Refused tests target harmless or non-existent resources, so a
# misconfigured role could not destroy anything.
# Usage:  .\deploy\azure\10c-test-operator.ps1      (browser opens once: operator password + MFA)
param(
    [string] $Rg = 'rg-boursegpt',
    [string] $Tenant = 'a0d6bce4-69db-4c5e-83a2-28b9136bb5ef',
    [string] $ProfileDir = "$HOME\.azure-boursegpt-operator"
)
$ErrorActionPreference = 'Stop'
$adminProfile = $env:AZURE_CONFIG_DIR
$env:AZURE_CONFIG_DIR = $ProfileDir
try {
    # -join '': a native command with no output gives an empty value that -notlike treats as false.
    $who = (az account show --query user.name -o tsv 2>$null) -join ''
    if (-not $who.StartsWith('boursegpt-operator@')) {
        Write-Host 'Sign in as boursegpt-operator (device code: open the URL, enter the code)...'
        az login --tenant $Tenant --use-device-code --only-show-errors -o none
        if ($LASTEXITCODE) { throw 'operator login failed' }
        $who = (az account show --query user.name -o tsv) -join ''
    }
    if (-not $who.StartsWith('boursegpt-operator@')) { throw "signed in as '$who', not the operator" }
    $sub = az account show --query id -o tsv
    $vmId = "/subscriptions/$sub/resourceGroups/$Rg/providers/Microsoft.Compute/virtualMachines"
    $myIp = (Invoke-RestMethod https://api.ipify.org).Trim()

    $results = [System.Collections.Generic.List[object]]::new()
    function Test-Op([string] $Name, [string] $Expect, [scriptblock] $Cmd) {
        $global:LASTEXITCODE = 0
        try { $out = & $Cmd 2>&1 | Out-String; $code = $LASTEXITCODE } catch { $out = "$_"; $code = 1 }
        $denied = $out -match 'AuthorizationFailed|does not have authorization|Forbidden|LinkedAuthorizationFailed'
        $got = if ($denied) { 'DENIED' } elseif ($code) { 'ERROR' } else { 'ALLOWED' }
        $detail = if ($denied) { ([regex]::Match($out, "action '([^']+)'")).Groups[1].Value } elseif ($got -eq 'ERROR') { ($out -split "`n")[0].Trim() } else { '' }
        $results.Add([pscustomobject]@{ Test = $Name; Expected = $Expect; Got = $got; Pass = ($got -eq $Expect); Detail = $detail })
        Write-Host ("{0,-46} {1,-8} {2}" -f $Name, $got, $(if ($got -eq $Expect) { 'ok' } else { 'UNEXPECTED' }))
    }

    Write-Host "`nOperator: $who`n"
    # --- must be allowed -------------------------------------------------------
    Test-Op 'List resource groups (sees only rg-boursegpt)' 'ALLOWED' { $g = az group list --query '[].name' -o tsv; if ($g -ne $Rg) { throw "sees: $g" }; $g }
    Test-Op 'List VMs and power state' 'ALLOWED' { az vm list -g $Rg -d --query '[].powerState' -o tsv }
    Test-Op "Point SSH rule at current IP ($myIp)" 'ALLOWED' { az network nsg rule update -g $Rg --nsg-name nsg-web -n Allow-SSH-admin --source-address-prefixes "$myIp/32" -o none }
    Test-Op 'Deallocate vm2-db' 'ALLOWED' { az vm deallocate -g $Rg -n vm2-db -o none }
    Test-Op 'Start vm2-db' 'ALLOWED' { az vm start -g $Rg -n vm2-db -o none }
    # --- must be refused ---------------------------------------------------------
    Test-Op 'Run Command on vm2-db (root on the DB server)' 'DENIED' { az vm run-command invoke -g $Rg -n vm2-db --command-id RunShellScript --scripts id -o none }
    Test-Op 'Reset SSH key on vm2-db (VMAccess extension)' 'DENIED' { az vm user update -g $Rg -n vm2-db -u operator-test --ssh-key-value 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOperatorTestKeyOperatorTestKeyOperatorTes x' -o none }
    Test-Op 'Modify a VM (PATCH a tag)' 'DENIED' {
        $b = New-TemporaryFile; [IO.File]::WriteAllText($b, '{"tags":{"operatortest":"1"}}')
        try { az rest --method patch --url "https://management.azure.com$vmId/vm2-db?api-version=2024-07-01" --body "@$b" -o none } finally { Remove-Item $b } }
    Test-Op 'Delete a VM (non-existent name)' 'DENIED' { az rest --method delete --url "https://management.azure.com$vmId/vm-does-not-exist?api-version=2024-07-01" -o none }
    Test-Op 'Create a resource (NSG)' 'DENIED' { az network nsg create -g $Rg -n nsg-operator-test -o none }
    # ARM answers 200 with the list filtered to what the caller may read: empty = no access.
    Test-Op 'Read role assignments (list comes back empty)' 'DENIED' {
        $ids = @(az rest --method get --url "https://management.azure.com/subscriptions/$sub/resourceGroups/$Rg/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01" --query 'value[].id' -o tsv)
        if ($ids.Count -eq 0 -or -not $ids[0]) { "AuthorizationFailed: 0 assignments visible (filtered) - action 'Microsoft.Authorization/roleAssignments/read'" } else { "sees $($ids.Count) assignments" } }
    Test-Op 'Grant itself a role (Reader on rg)' 'DENIED' { az role assignment create --assignee-object-id 63e569d0-6807-42a7-a8e0-54c4eaced59e --assignee-principal-type User --role Reader --scope "/subscriptions/$sub/resourceGroups/$Rg" -o none }
    Test-Op 'Read the subscription budget' 'DENIED' { az rest --method get --url "https://management.azure.com/subscriptions/$sub/providers/Microsoft.Consumption/budgets?api-version=2023-05-01" -o none }

    "`n" + ($results | Format-Table Test, Expected, Got, Pass, Detail -AutoSize | Out-String -Width 220)
    $failed = @($results | Where-Object { -not $_.Pass })
    if ($failed) { Write-Warning "$($failed.Count) unexpected result(s)" } else { "All $($results.Count) checks as expected." }
} finally {
    $env:AZURE_CONFIG_DIR = $adminProfile
}
exit $(if ($failed) { 1 } else { 0 })   # not the last (expectedly refused) az call's code
