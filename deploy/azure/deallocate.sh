#!/bin/sh
# VM1: deallocate VM2 then VM1 itself through the Azure Resource Manager API, authenticated
# with VM1's system-assigned managed identity (no stored secret). The identity holds only the
# custom role "BourseGPT VM Deallocator" (read + deallocate) on the two VMs.
# Installed as /usr/local/sbin/boursegpt-deallocate, run by boursegpt-deallocate.timer.
set -eu
IMDS=http://169.254.169.254/metadata
API=2024-07-01

token=$(curl -sf -H Metadata:true \
    "$IMDS/identity/oauth2/token?api-version=2018-02-01&resource=https://management.azure.com/" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
info=$(curl -sf -H Metadata:true "$IMDS/instance/compute?api-version=2021-02-01" \
    | python3 -c 'import json,sys; c=json.load(sys.stdin); print(c["subscriptionId"], c["resourceGroupName"])')
sub=${info% *}
rg=${info#* }

for vm in vm2-db vm1-web; do   # VM1 last: it is the machine running this script
    code=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $token" \
        -H 'Content-Length: 0' \
        "https://management.azure.com/subscriptions/$sub/resourceGroups/$rg/providers/Microsoft.Compute/virtualMachines/$vm/deallocate?api-version=$API")
    echo "deallocate $vm -> HTTP $code"
    [ "$code" = 200 ] || [ "$code" = 202 ] || exit 1
done
