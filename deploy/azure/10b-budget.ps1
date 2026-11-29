# TODO block 10b - monthly budget with e-mail alerts at $20 and $50 on the whole subscription.
# Usage:  .\deploy\azure\10b-budget.ps1                 (alerts go to the signed-in account)
#         .\deploy\azure\10b-budget.ps1 -Email me@example.com
# Idempotent: PUT replaces the budget.
param(
    [string] $Email = (az account show --query user.name -o tsv),
    [int]    $Amount = 50
)
$ErrorActionPreference = 'Stop'

$sub = az account show --query id -o tsv
$start = (Get-Date -Day 1).ToString('yyyy-MM-01T00:00:00Z')
$end = (Get-Date -Day 1).AddMonths(12).ToString('yyyy-MM-01T00:00:00Z')

function New-Alert([int] $Percent, [string] $Kind) {
    @{ enabled = $true; operator = 'GreaterThanOrEqualTo'; threshold = $Percent
       thresholdType = $Kind; contactEmails = @($Email) }
}

$body = @{
    properties = @{
        category   = 'Cost'
        amount     = $Amount
        timeGrain  = 'Monthly'
        timePeriod = @{ startDate = $start; endDate = $end }
        notifications = @{
            'actual-20usd'   = New-Alert 40 'Actual'       # $20 spent this month
            'actual-50usd'   = New-Alert 100 'Actual'      # $50 spent this month
            'forecast-50usd' = New-Alert 100 'Forecasted'  # on track to reach $50
        }
    }
}
$tmp = New-TemporaryFile
[IO.File]::WriteAllText($tmp, ($body | ConvertTo-Json -Depth 6))   # UTF-8, no BOM
try {
    az rest --method put --only-show-errors -o none `
        --url "https://management.azure.com/subscriptions/$sub/providers/Microsoft.Consumption/budgets/budget-boursegpt?api-version=2023-05-01" `
        --body "@$tmp"
    if ($LASTEXITCODE) { throw 'budget creation failed' }
} finally { Remove-Item $tmp }

"Budget 'budget-boursegpt': `$$Amount/month, alerts at `$20 and `$$Amount -> $Email ($start -> $end)"
