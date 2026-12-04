#!/bin/sh
# Compile and lint the Bicep templates. Offline: contacts no Azure subscription.
# Run from the repository root inside the Azure CLI container, for example:
#   docker run --rm -v "<repo>:/repo" -w /repo mcr.microsoft.com/azure-cli:latest sh infra/scripts/validate.sh
# Generated ARM JSON goes to stdout and is discarded; nothing is written to the repository.
set -eu

export AZURE_CORE_COLLECT_TELEMETRY=false

az bicep install --only-show-errors >/dev/null
az bicep version

status=0
for f in infra/main.bicep infra/modules/*.bicep; do
  echo "== build $f"
  az bicep build --file "$f" --stdout >/dev/null || status=1
  echo "== lint $f"
  az bicep lint --file "$f" || status=1
done

echo "== build-params infra/main.bicepparam"
az bicep build-params --file infra/main.bicepparam --stdout >/dev/null || status=1

echo "== lint infra/main.bicepparam"
az bicep lint --file infra/main.bicepparam || status=1

if [ "$status" -eq 0 ]; then echo "VALIDATION OK"; else echo "VALIDATION FAILED"; fi
exit "$status"
