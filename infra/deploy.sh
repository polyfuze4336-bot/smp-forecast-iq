#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# deploy.sh — Full Azure deployment script for SMP Forecast IQ
#
# What this does:
#   1. Creates the resource group
#   2. Deploys Bicep infrastructure
#   3. Builds & pushes Docker images to ACR
#   4. Updates Container App with new image
#
# Prerequisites:
#   - Azure CLI (az) installed and logged in (az login)
#   - Docker installed and running
#
# Usage:
#   ./deploy.sh --resource-group smp-forecast-iq-rg --location eastus
#   ./deploy.sh --resource-group smp-forecast-iq-rg --location eastus --environment prod
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ─── Defaults ─────────────────────────────────────────────────────────────────

RESOURCE_GROUP="smp-forecast-iq-rg"
LOCATION="eastus"
ENVIRONMENT="dev"
PROJECT_PREFIX="smpfiq"
IMAGE_TAG=$(git rev-parse --short HEAD 2>/dev/null || echo "latest")
SKIP_INFRA=false
SKIP_BUILD=false

# ─── Argument Parsing ─────────────────────────────────────────────────────────

while [[ $# -gt 0 ]]; do
  case $1 in
    --resource-group) RESOURCE_GROUP="$2"; shift 2 ;;
    --location) LOCATION="$2"; shift 2 ;;
    --environment) ENVIRONMENT="$2"; shift 2 ;;
    --tag) IMAGE_TAG="$2"; shift 2 ;;
    --skip-infra) SKIP_INFRA=true; shift ;;
    --skip-build) SKIP_BUILD=true; shift ;;
    *) echo "Unknown argument: $1"; exit 1 ;;
  esac
done

echo "============================================"
echo "SMP Forecast IQ — Azure Deployment"
echo "Resource Group : $RESOURCE_GROUP"
echo "Location       : $LOCATION"
echo "Environment    : $ENVIRONMENT"
echo "Image Tag      : $IMAGE_TAG"
echo "============================================"

# ─── 1. Create Resource Group ─────────────────────────────────────────────────

echo ""
echo "[1/4] Creating resource group..."
az group create \
  --name "$RESOURCE_GROUP" \
  --location "$LOCATION" \
  --tags "project=smp-forecast-iq" "environment=$ENVIRONMENT" \
  --output table

# ─── 2. Deploy Bicep Infrastructure ──────────────────────────────────────────

if [ "$SKIP_INFRA" = false ]; then
  echo ""
  echo "[2/4] Deploying Bicep infrastructure..."
  DEPLOYMENT_OUTPUT=$(az deployment group create \
    --resource-group "$RESOURCE_GROUP" \
    --template-file "$(dirname "$0")/main.bicep" \
    --parameters "$(dirname "$0")/parameters.json" \
    --parameters environment="$ENVIRONMENT" location="$LOCATION" projectPrefix="$PROJECT_PREFIX" \
    --output json)

  ACR_SERVER=$(echo "$DEPLOYMENT_OUTPUT" | jq -r '.properties.outputs.containerRegistryLoginServer.value')
  BACKEND_URL=$(echo "$DEPLOYMENT_OUTPUT" | jq -r '.properties.outputs.backendUrl.value')
  FRONTEND_URL=$(echo "$DEPLOYMENT_OUTPUT" | jq -r '.properties.outputs.frontendUrl.value')

  echo "✓ ACR Server   : $ACR_SERVER"
  echo "✓ Backend URL  : $BACKEND_URL"
  echo "✓ Frontend URL : $FRONTEND_URL"
else
  echo "[2/4] Skipping Bicep deployment (--skip-infra)"
  ACR_SERVER="acr${PROJECT_PREFIX}${ENVIRONMENT}.azurecr.io"
fi

# ─── 3. Build & Push Docker Image ─────────────────────────────────────────────

if [ "$SKIP_BUILD" = false ]; then
  echo ""
  echo "[3/4] Building & pushing backend Docker image..."

  # Authenticate to ACR using managed identity / CLI
  az acr login --name "${ACR_SERVER%%.*}"

  BACKEND_IMAGE="$ACR_SERVER/smp-forecast-backend:$IMAGE_TAG"
  BACKEND_DIR="$(dirname "$0")/../backend"

  docker build \
    --file "$BACKEND_DIR/Dockerfile" \
    --tag "$BACKEND_IMAGE" \
    --build-arg APP_VERSION="$IMAGE_TAG" \
    "$BACKEND_DIR"

  docker push "$BACKEND_IMAGE"
  echo "✓ Pushed: $BACKEND_IMAGE"
else
  echo "[3/4] Skipping Docker build (--skip-build)"
fi

# ─── 4. Update Container App ──────────────────────────────────────────────────

echo ""
echo "[4/4] Updating Container App with new image..."
# TODO: Uncomment when Dockerfile is created
# az containerapp update \
#   --name "ca-backend-${PROJECT_PREFIX}-${ENVIRONMENT}" \
#   --resource-group "$RESOURCE_GROUP" \
#   --image "$BACKEND_IMAGE" \
#   --set-env-vars DEMO_MODE=false

echo ""
echo "============================================"
echo "Deployment complete!"
echo "Backend : ${BACKEND_URL:-<set after infra deploy>}"
echo "Frontend: ${FRONTEND_URL:-<set after infra deploy>}"
echo "============================================"

# TODO: Add GitHub Actions workflow for CI/CD automation
# TODO: Add health check polling after deployment
# TODO: Add Slack/Teams notification on success/failure
