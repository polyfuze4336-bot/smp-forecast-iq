#!/usr/bin/env bash
# =============================================================================
# deploy_azure.sh — SMP Forecast IQ  Azure Deployment (Bash / Linux / macOS)
#
# Reads resources.detected.json (if present) and:
#   • Reuses existing Azure resources wherever can_reuse=true
#   • Creates only the resources marked create_required=true
#   • Tags every new resource consistently
#   • Wires Managed Identity on all compute resources
#   • Writes infra/.env.azure at the end with resolved values
#
# Prerequisites:
#   az login  (or service principal via AZURE_* env vars)
#   jq        (https://jqlang.github.io/jq/)
#
# Usage:
#   ./infra/deploy_azure.sh [OPTIONS]
#
# Options:
#   -g, --resource-group NAME   Resource group name  (default: smp-forecast-iq-rg)
#   -l, --location       NAME   Azure region          (default: eastus)
#   -e, --environment    NAME   dev | staging | prod  (default: dev)
#   -s, --subscription   ID     Override subscription
#   -p, --prefix         STR    Resource name prefix  (default: smpfiq)
#       --detected       PATH   Path to resources.detected.json
#       --dry-run               Print planned actions without executing
#       --skip-openai           Do not create Azure OpenAI (use existing or skip)
# =============================================================================

set -euo pipefail

# ── ANSI colours ──────────────────────────────────────────────────────────────
RED='\033[0;31m'; YELLOW='\033[1;33m'; GREEN='\033[0;32m'
CYAN='\033[0;36m'; BOLD='\033[1m'; RESET='\033[0m'

log_info()    { echo -e "${CYAN}[INFO]${RESET}  $*"; }
log_ok()      { echo -e "${GREEN}[OK]${RESET}    $*"; }
log_warn()    { echo -e "${YELLOW}[WARN]${RESET}  $*"; }
log_error()   { echo -e "${RED}[ERROR]${RESET} $*"; }
log_section() { echo -e "\n${BOLD}── $* ──────────────────────────────────────${RESET}"; }
dry_run()     { echo -e "${YELLOW}[DRY-RUN]${RESET} $*"; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Defaults ──────────────────────────────────────────────────────────────────
RESOURCE_GROUP="smp-forecast-iq-rg"
LOCATION="eastus"
ENVIRONMENT="dev"
SUBSCRIPTION=""
PREFIX="smpfiq"
DETECTED_JSON="${SCRIPT_DIR}/resources.detected.json"
DRY_RUN=false
SKIP_OPENAI=false

# ── Argument Parsing ──────────────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
  case "$1" in
    -g|--resource-group) RESOURCE_GROUP="$2"; shift 2 ;;
    -l|--location)       LOCATION="$2";       shift 2 ;;
    -e|--environment)    ENVIRONMENT="$2";    shift 2 ;;
    -s|--subscription)   SUBSCRIPTION="$2";   shift 2 ;;
    -p|--prefix)         PREFIX="$2";         shift 2 ;;
       --detected)       DETECTED_JSON="$2";  shift 2 ;;
       --dry-run)        DRY_RUN=true;        shift   ;;
       --skip-openai)    SKIP_OPENAI=true;    shift   ;;
    *) log_error "Unknown argument: $1"; exit 1 ;;
  esac
done

# ── Computed Names (used when creating resources) ─────────────────────────────
SUFFIX="${PREFIX}-${ENVIRONMENT}"
STORAGE_NAME="${PREFIX}st${ENVIRONMENT}"        # must be lowercase, ≤24 chars, globally unique
KEYVAULT_NAME="kv-${SUFFIX}"
APPINSIGHTS_NAME="ai-${SUFFIX}"
LAW_NAME="law-${SUFFIX}"
ML_WORKSPACE_NAME="mlw-${SUFFIX}"
OPENAI_NAME="oai-${SUFFIX}"
ACR_NAME="${PREFIX}acr${ENVIRONMENT}"
CAE_NAME="cae-${SUFFIX}"
BACKEND_CA_NAME="ca-backend-${SUFFIX}"
FRONTEND_SWA_NAME="swa-${SUFFIX}"

# ── Tags applied to every new resource ───────────────────────────────────────
CURRENT_USER=$(az account show --query user.name -o tsv 2>/dev/null || echo "unknown")
TAGS=(
  "Project=SMP-Forecast-IQ"
  "Demo=Energy-Market-Forecasting"
  "Owner=${CURRENT_USER}"
  "CostControl=Ignore"
  "SecurityControl=Ignore"
  "Environment=${ENVIRONMENT}"
)
TAG_ARGS=()
for t in "${TAGS[@]}"; do TAG_ARGS+=("$t"); done

# ── Helpers ───────────────────────────────────────────────────────────────────

require_tool() {
  command -v "$1" &>/dev/null || {
    log_error "'$1' is required but not installed."
    [[ "$1" == "jq" ]] && log_error "Install jq: https://jqlang.github.io/jq/download/"
    [[ "$1" == "az" ]] && log_error "Install Azure CLI: https://aka.ms/installazurecli"
    exit 1
  }
}

az_run() {
  if $DRY_RUN; then
    dry_run "az $*"
    return 0
  fi
  az "$@"
}

# Query resources.detected.json for a given ARM type.
# Returns "REUSE:<name>:<rg>" or "CREATE" or "SKIP".
lookup_detected() {
  local arm_type="$1"
  if [[ ! -f "$DETECTED_JSON" ]]; then
    echo "CREATE"; return
  fi
  local entry
  entry=$(jq -r --arg t "$arm_type" \
    '.resources[] | select(.resource_type == $t) | @base64' \
    "$DETECTED_JSON" 2>/dev/null | head -1)
  [[ -z "$entry" ]] && { echo "CREATE"; return; }

  local decoded; decoded=$(echo "$entry" | base64 --decode)
  local can_reuse; can_reuse=$(echo "$decoded" | jq -r '.can_reuse')
  local create_req; create_req=$(echo "$decoded" | jq -r '.create_required')
  local name; name=$(echo "$decoded" | jq -r '.name')
  local rg;   rg=$(echo "$decoded" | jq -r '.resource_group')

  if [[ "$can_reuse" == "true" && "$name" != "<not provisioned>" ]]; then
    echo "REUSE:${name}:${rg}"
  else
    echo "CREATE"
  fi
}

set_sub_args() {
  SUB_ARGS=()
  [[ -n "$SUBSCRIPTION" ]] && SUB_ARGS=("--subscription" "$SUBSCRIPTION")
}

# Write a key=value pair to the .env.azure output file
env_write() {
  echo "$1=$2" >> "${SCRIPT_DIR}/.env.azure"
}

# ── Preflight ─────────────────────────────────────────────────────────────────

log_section "Preflight"
require_tool az
require_tool jq

set_sub_args

# Validate login
ACCOUNT_INFO=$(az account show "${SUB_ARGS[@]}" -o json 2>/dev/null) || {
  log_error "Not logged in. Run: az login"
  exit 1
}
SUBSCRIPTION_ID=$(echo "$ACCOUNT_INFO" | jq -r '.id')
TENANT_ID=$(echo "$ACCOUNT_INFO"       | jq -r '.tenantId')
SUB_NAME=$(echo "$ACCOUNT_INFO"        | jq -r '.name')

log_info "Subscription : ${SUB_NAME} (${SUBSCRIPTION_ID})"
log_info "Tenant       : ${TENANT_ID}"
log_info "Location     : ${LOCATION}"
log_info "Environment  : ${ENVIRONMENT}"
log_info "Dry run      : ${DRY_RUN}"
[[ -f "$DETECTED_JSON" ]] \
  && log_info "Detected JSON: ${DETECTED_JSON}" \
  || log_warn "resources.detected.json not found — all resources will be created"

# Initialise output .env file
> "${SCRIPT_DIR}/.env.azure"
env_write "AZURE_SUBSCRIPTION_ID" "$SUBSCRIPTION_ID"
env_write "AZURE_TENANT_ID"       "$TENANT_ID"
env_write "AZURE_LOCATION"        "$LOCATION"
env_write "AZURE_ENVIRONMENT"     "$ENVIRONMENT"

# =============================================================================
# 1. RESOURCE GROUP
# =============================================================================
log_section "1 · Resource Group"

if az group show --name "$RESOURCE_GROUP" "${SUB_ARGS[@]}" &>/dev/null; then
  log_ok "Resource group already exists: ${RESOURCE_GROUP}"
else
  log_info "Creating resource group: ${RESOURCE_GROUP}"
  az_run group create \
    --name "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${RESOURCE_GROUP}"
fi
env_write "AZURE_RESOURCE_GROUP" "$RESOURCE_GROUP"

# =============================================================================
# 2. LOG ANALYTICS WORKSPACE  (prerequisite for App Insights)
# =============================================================================
log_section "2 · Log Analytics Workspace"

_detected=$(lookup_detected "Microsoft.OperationalInsights/workspaces")
if [[ "$_detected" == CREATE ]]; then
  log_info "Creating Log Analytics workspace: ${LAW_NAME}"
  az_run monitor log-analytics workspace create \
    --resource-group "$RESOURCE_GROUP" \
    --workspace-name "$LAW_NAME" \
    --location "$LOCATION" \
    --retention-time 30 \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${LAW_NAME}"
  LAW_ID=$(az monitor log-analytics workspace show \
    --resource-group "$RESOURCE_GROUP" \
    --workspace-name "$LAW_NAME" \
    "${SUB_ARGS[@]}" \
    --query id -o tsv 2>/dev/null || echo "")
else
  IFS=':' read -r _ LAW_NAME LAW_RG <<< "$_detected"
  log_ok "Reusing Log Analytics workspace: ${LAW_NAME} (${LAW_RG})"
  LAW_ID=$(az monitor log-analytics workspace show \
    --resource-group "$LAW_RG" \
    --workspace-name "$LAW_NAME" \
    "${SUB_ARGS[@]}" \
    --query id -o tsv 2>/dev/null || echo "")
fi
env_write "LOG_ANALYTICS_WORKSPACE_NAME" "$LAW_NAME"
env_write "LOG_ANALYTICS_WORKSPACE_ID"   "$LAW_ID"

# =============================================================================
# 3. APPLICATION INSIGHTS
# =============================================================================
log_section "3 · Application Insights"

_detected=$(lookup_detected "Microsoft.Insights/components")
if [[ "$_detected" == CREATE ]]; then
  log_info "Creating Application Insights: ${APPINSIGHTS_NAME}"
  az_run monitor app-insights component create \
    --app "$APPINSIGHTS_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --kind web \
    --workspace "$LAW_ID" \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${APPINSIGHTS_NAME}"
  AI_NAME="$APPINSIGHTS_NAME"
  AI_RG="$RESOURCE_GROUP"
else
  IFS=':' read -r _ AI_NAME AI_RG <<< "$_detected"
  log_ok "Reusing Application Insights: ${AI_NAME} (${AI_RG})"
fi

AI_CONN=$(az monitor app-insights component show \
  --app "$AI_NAME" \
  --resource-group "$AI_RG" \
  "${SUB_ARGS[@]}" \
  --query connectionString -o tsv 2>/dev/null || echo "")
env_write "APPLICATIONINSIGHTS_NAME"              "$AI_NAME"
env_write "APPLICATIONINSIGHTS_CONNECTION_STRING" "$AI_CONN"

# =============================================================================
# 4. STORAGE ACCOUNT (ADLS Gen2)
# =============================================================================
log_section "4 · Storage Account (ADLS Gen2)"

_detected=$(lookup_detected "Microsoft.Storage/storageAccounts")
if [[ "$_detected" == CREATE ]]; then
  log_info "Creating storage account: ${STORAGE_NAME}"
  az_run storage account create \
    --name "$STORAGE_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --sku Standard_LRS \
    --kind StorageV2 \
    --enable-hierarchical-namespace true \
    --https-only true \
    --min-tls-version TLS1_2 \
    --allow-blob-public-access false \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${STORAGE_NAME}"
  ST_NAME="$STORAGE_NAME"
  ST_RG="$RESOURCE_GROUP"
else
  IFS=':' read -r _ ST_NAME ST_RG <<< "$_detected"
  log_ok "Reusing storage account: ${ST_NAME} (${ST_RG})"
fi

env_write "AZURE_STORAGE_ACCOUNT_NAME" "$ST_NAME"
env_write "AZURE_STORAGE_RESOURCE_GROUP" "$ST_RG"
# Note: avoid writing the connection string to .env in production — use Managed Identity
log_warn "Use Managed Identity for storage access; connection string intentionally omitted."

# =============================================================================
# 5. KEY VAULT
# =============================================================================
log_section "5 · Key Vault"

_detected=$(lookup_detected "Microsoft.KeyVault/vaults")
if [[ "$_detected" == CREATE ]]; then
  log_info "Creating Key Vault: ${KEYVAULT_NAME}"
  az_run keyvault create \
    --name "$KEYVAULT_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --enable-rbac-authorization true \
    --enable-soft-delete true \
    --retention-days 7 \
    --sku standard \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${KEYVAULT_NAME}"
  KV_NAME="$KEYVAULT_NAME"
  KV_RG="$RESOURCE_GROUP"
else
  IFS=':' read -r _ KV_NAME KV_RG <<< "$_detected"
  log_ok "Reusing Key Vault: ${KV_NAME} (${KV_RG})"
fi

KV_URI=$(az keyvault show \
  --name "$KV_NAME" \
  --resource-group "$KV_RG" \
  "${SUB_ARGS[@]}" \
  --query properties.vaultUri -o tsv 2>/dev/null || echo "")
env_write "AZURE_KEY_VAULT_NAME" "$KV_NAME"
env_write "AZURE_KEY_VAULT_URI"  "$KV_URI"

# =============================================================================
# 6. AZURE MACHINE LEARNING WORKSPACE
# =============================================================================
log_section "6 · Azure Machine Learning Workspace"

_detected=$(lookup_detected "Microsoft.MachineLearningServices/workspaces")
if [[ "$_detected" == CREATE ]]; then
  log_info "Creating Azure ML workspace: ${ML_WORKSPACE_NAME}"

  # Resolve required resource IDs
  ST_ID=$(az storage account show \
    --name "$ST_NAME" \
    --resource-group "$ST_RG" \
    "${SUB_ARGS[@]}" \
    --query id -o tsv 2>/dev/null || echo "")
  AI_ID=$(az monitor app-insights component show \
    --app "$AI_NAME" \
    --resource-group "$AI_RG" \
    "${SUB_ARGS[@]}" \
    --query id -o tsv 2>/dev/null || echo "")
  KV_ID=$(az keyvault show \
    --name "$KV_NAME" \
    --resource-group "$KV_RG" \
    "${SUB_ARGS[@]}" \
    --query id -o tsv 2>/dev/null || echo "")

  az_run ml workspace create \
    --name "$ML_WORKSPACE_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --storage-account "$ST_ID" \
    --application-insights "$AI_ID" \
    --keyvault "$KV_ID" \
    --identity-type SystemAssigned \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${ML_WORKSPACE_NAME}"
  ML_NAME="$ML_WORKSPACE_NAME"
  ML_RG="$RESOURCE_GROUP"
else
  IFS=':' read -r _ ML_NAME ML_RG <<< "$_detected"
  log_ok "Reusing ML workspace: ${ML_NAME} (${ML_RG})"
fi

env_write "AZURE_ML_WORKSPACE"        "$ML_NAME"
env_write "AZURE_ML_RESOURCE_GROUP"   "$ML_RG"

# =============================================================================
# 7. AZURE OPENAI  (only if no reusable one found and --skip-openai not set)
# =============================================================================
log_section "7 · Azure OpenAI"

_detected=$(lookup_detected "Microsoft.CognitiveServices/accounts")
if [[ "$_detected" == CREATE ]] && ! $SKIP_OPENAI; then
  log_info "Creating Azure OpenAI account: ${OPENAI_NAME}"
  # NOTE: Azure OpenAI availability is region-specific.
  # Supported regions as of 2026: eastus, eastus2, swedencentral, westeurope, australiaeast
  OPENAI_LOCATION="${LOCATION}"

  az_run cognitiveservices account create \
    --name "$OPENAI_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$OPENAI_LOCATION" \
    --kind OpenAI \
    --sku S0 \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none \
    --yes || {
      log_warn "Azure OpenAI creation failed (quota or region unavailable)."
      log_warn "Try: --location swedencentral or request quota at https://aka.ms/oai/access"
      OPENAI_NAME=""
    }
  [[ -n "$OPENAI_NAME" ]] && log_ok "Created: ${OPENAI_NAME}"
  OAI_NAME="${OPENAI_NAME}"
  OAI_RG="$RESOURCE_GROUP"
elif [[ "$_detected" != CREATE ]]; then
  IFS=':' read -r _ OAI_NAME OAI_RG <<< "$_detected"
  log_ok "Reusing Azure OpenAI: ${OAI_NAME} (${OAI_RG})"
else
  log_info "Skipping Azure OpenAI (--skip-openai)"
  OAI_NAME=""; OAI_RG=""
fi

if [[ -n "$OAI_NAME" ]]; then
  OAI_ENDPOINT=$(az cognitiveservices account show \
    --name "$OAI_NAME" \
    --resource-group "$OAI_RG" \
    "${SUB_ARGS[@]}" \
    --query properties.endpoint -o tsv 2>/dev/null || echo "")
  env_write "AZURE_OPENAI_NAME"     "$OAI_NAME"
  env_write "AZURE_OPENAI_ENDPOINT" "$OAI_ENDPOINT"
  # Key intentionally omitted — use Managed Identity / Key Vault reference
  log_warn "Azure OpenAI key not written to .env — store in Key Vault and reference via Managed Identity."
else
  env_write "AZURE_OPENAI_NAME"     ""
  env_write "AZURE_OPENAI_ENDPOINT" ""
fi

# =============================================================================
# 8. CONTAINER REGISTRY
# =============================================================================
log_section "8 · Azure Container Registry"

if az acr show --name "$ACR_NAME" --resource-group "$RESOURCE_GROUP" \
   "${SUB_ARGS[@]}" &>/dev/null; then
  log_ok "ACR already exists: ${ACR_NAME}"
else
  log_info "Creating Container Registry: ${ACR_NAME}"
  az_run acr create \
    --name "$ACR_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --sku Basic \
    --admin-enabled false \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${ACR_NAME}"
fi

ACR_SERVER=$(az acr show \
  --name "$ACR_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  "${SUB_ARGS[@]}" \
  --query loginServer -o tsv 2>/dev/null || echo "${ACR_NAME}.azurecr.io")
env_write "AZURE_CONTAINER_REGISTRY_NAME"   "$ACR_NAME"
env_write "AZURE_CONTAINER_REGISTRY_SERVER" "$ACR_SERVER"

# =============================================================================
# 9. CONTAINER APPS ENVIRONMENT  (backend)
# =============================================================================
log_section "9 · Container Apps Environment"

_detected=$(lookup_detected "Microsoft.App/managedEnvironments")
if [[ "$_detected" == CREATE ]]; then
  log_info "Creating Container Apps environment: ${CAE_NAME}"
  az_run containerapp env create \
    --name "$CAE_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --logs-workspace-id "$LAW_ID" \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${CAE_NAME}"
  CAE_NAME_FINAL="$CAE_NAME"
  CAE_RG="$RESOURCE_GROUP"
else
  IFS=':' read -r _ CAE_NAME_FINAL CAE_RG <<< "$_detected"
  log_ok "Reusing Container Apps environment: ${CAE_NAME_FINAL} (${CAE_RG})"
fi
env_write "CONTAINER_APPS_ENV_NAME" "$CAE_NAME_FINAL"
env_write "CONTAINER_APPS_ENV_RG"   "$CAE_RG"

# =============================================================================
# 10. BACKEND — Azure Container App (FastAPI)
# =============================================================================
log_section "10 · Backend Container App"

if az containerapp show \
   --name "$BACKEND_CA_NAME" \
   --resource-group "$RESOURCE_GROUP" \
   "${SUB_ARGS[@]}" &>/dev/null; then
  log_ok "Backend Container App already exists: ${BACKEND_CA_NAME}"
else
  log_info "Creating backend Container App: ${BACKEND_CA_NAME}"
  # Uses a placeholder image — update after first Docker build
  az_run containerapp create \
    --name "$BACKEND_CA_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --environment "$CAE_NAME_FINAL" \
    --image "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest" \
    --target-port 8000 \
    --ingress external \
    --min-replicas 0 \
    --max-replicas 3 \
    --cpu 0.5 \
    --memory 1Gi \
    --system-assigned \
    --env-vars \
      "DEMO_MODE=true" \
      "APP_VERSION=0.1.0" \
      "AZURE_KEY_VAULT_URI=${KV_URI}" \
      "APPLICATIONINSIGHTS_CONNECTION_STRING=${AI_CONN}" \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${BACKEND_CA_NAME} (placeholder image)"
  log_warn "Update the image after building: az containerapp update --image <acr>/<image>:<tag>"
fi

# Grant backend Managed Identity access to Key Vault (Secrets User)
BACKEND_PRINCIPAL=$(az containerapp show \
  --name "$BACKEND_CA_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  "${SUB_ARGS[@]}" \
  --query identity.principalId -o tsv 2>/dev/null || echo "")

KV_ID_FULL=$(az keyvault show \
  --name "$KV_NAME" \
  --resource-group "$KV_RG" \
  "${SUB_ARGS[@]}" \
  --query id -o tsv 2>/dev/null || echo "")

if [[ -n "$BACKEND_PRINCIPAL" && -n "$KV_ID_FULL" ]]; then
  log_info "Granting backend MI Key Vault Secrets User role..."
  az_run role assignment create \
    --assignee-object-id "$BACKEND_PRINCIPAL" \
    --assignee-principal-type ServicePrincipal \
    --role "Key Vault Secrets User" \
    --scope "$KV_ID_FULL" \
    "${SUB_ARGS[@]}" \
    --output none 2>/dev/null || log_warn "Role assignment skipped (may already exist)."
fi

# Grant backend Managed Identity ACR Pull
ACR_ID=$(az acr show \
  --name "$ACR_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  "${SUB_ARGS[@]}" \
  --query id -o tsv 2>/dev/null || echo "")

if [[ -n "$BACKEND_PRINCIPAL" && -n "$ACR_ID" ]]; then
  log_info "Granting backend MI AcrPull role on ACR..."
  az_run role assignment create \
    --assignee-object-id "$BACKEND_PRINCIPAL" \
    --assignee-principal-type ServicePrincipal \
    --role "AcrPull" \
    --scope "$ACR_ID" \
    "${SUB_ARGS[@]}" \
    --output none 2>/dev/null || log_warn "ACR role assignment skipped (may already exist)."
fi

BACKEND_FQDN=$(az containerapp show \
  --name "$BACKEND_CA_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  "${SUB_ARGS[@]}" \
  --query properties.configuration.ingress.fqdn -o tsv 2>/dev/null || echo "")
env_write "BACKEND_CONTAINER_APP_NAME" "$BACKEND_CA_NAME"
env_write "BACKEND_URL"                "https://${BACKEND_FQDN}"

# =============================================================================
# 11. FRONTEND — Azure Static Web App
# =============================================================================
log_section "11 · Frontend Static Web App"

_detected=$(lookup_detected "Microsoft.Web/staticSites")
if [[ "$_detected" == CREATE ]]; then
  log_info "Creating Static Web App: ${FRONTEND_SWA_NAME}"
  az_run staticwebapp create \
    --name "$FRONTEND_SWA_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --location "$LOCATION" \
    --sku Free \
    --tags "${TAG_ARGS[@]}" \
    "${SUB_ARGS[@]}" \
    --output none
  log_ok "Created: ${FRONTEND_SWA_NAME}"
  SWA_NAME="$FRONTEND_SWA_NAME"
  SWA_RG="$RESOURCE_GROUP"
else
  IFS=':' read -r _ SWA_NAME SWA_RG <<< "$_detected"
  log_ok "Reusing Static Web App: ${SWA_NAME} (${SWA_RG})"
fi

SWA_URL=$(az staticwebapp show \
  --name "$SWA_NAME" \
  --resource-group "$SWA_RG" \
  "${SUB_ARGS[@]}" \
  --query defaultHostname -o tsv 2>/dev/null || echo "")
env_write "STATIC_WEB_APP_NAME" "$SWA_NAME"
env_write "FRONTEND_URL"        "https://${SWA_URL}"

# Update backend CORS to allow the SWA origin
if [[ -n "$SWA_URL" ]]; then
  log_info "Updating backend CORS to allow frontend: https://${SWA_URL}"
  az_run containerapp update \
    --name "$BACKEND_CA_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --set-env-vars "CORS_ORIGINS=https://${SWA_URL},http://localhost:3000" \
    "${SUB_ARGS[@]}" \
    --output none 2>/dev/null || log_warn "CORS update skipped"
fi

# =============================================================================
# 12. WRITE .env.azure + SUMMARY
# =============================================================================
log_section "12 · Finalise"

# Add frontend API base URL
env_write "NEXT_PUBLIC_API_BASE_URL" "https://${BACKEND_FQDN}"

log_ok ".env.azure written to: ${SCRIPT_DIR}/.env.azure"
log_warn "Do NOT commit .env.azure to source control — add it to .gitignore"

echo ""
echo -e "${BOLD}═══════════════════════════════════════════════════════════${RESET}"
echo -e "${BOLD}  Deployment Summary — SMP Forecast IQ${RESET}"
echo -e "${BOLD}═══════════════════════════════════════════════════════════${RESET}"
printf "  %-36s %s\n" "Resource Group:"          "$RESOURCE_GROUP"
printf "  %-36s %s\n" "Storage Account:"         "$ST_NAME"
printf "  %-36s %s\n" "Key Vault:"               "$KV_NAME"
printf "  %-36s %s\n" "App Insights:"            "$AI_NAME"
printf "  %-36s %s\n" "Log Analytics:"           "$LAW_NAME"
printf "  %-36s %s\n" "ML Workspace:"            "$ML_NAME"
printf "  %-36s %s\n" "Container Registry:"      "$ACR_NAME"
printf "  %-36s %s\n" "Container Apps Env:"      "$CAE_NAME_FINAL"
printf "  %-36s %s\n" "Backend URL:"             "https://${BACKEND_FQDN}"
printf "  %-36s %s\n" "Frontend URL:"            "https://${SWA_URL}"
[[ -n "$OAI_NAME" ]] && printf "  %-36s %s\n" "Azure OpenAI:" "$OAI_NAME"
echo -e "${BOLD}═══════════════════════════════════════════════════════════${RESET}"
echo ""
log_ok "Done. Next steps:"
echo "  1. Build & push Docker image:  docker build backend/ | docker push ${ACR_SERVER}/smp-forecast-backend:latest"
echo "  2. Update Container App image: az containerapp update --name ${BACKEND_CA_NAME} --resource-group ${RESOURCE_GROUP} --image ${ACR_SERVER}/smp-forecast-backend:latest"
echo "  3. Deploy frontend:            az staticwebapp deploy --name ${SWA_NAME} --app-location frontend/ --output-location .next"
echo "  4. Generate synthetic data:    python ml/generate_synthetic_energy_data.py"
echo ""
