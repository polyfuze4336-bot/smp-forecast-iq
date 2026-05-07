#Requires -Version 5.1
<#
.SYNOPSIS
    deploy_azure.ps1 — SMP Forecast IQ  Azure Deployment (PowerShell / Windows)

.DESCRIPTION
    Reads resources.detected.json (if present) and:
      • Reuses existing Azure resources wherever can_reuse=true
      • Creates only the resources marked create_required=true
      • Tags every new resource consistently
      • Wires Managed Identity on all compute resources
      • Writes infra/.env.azure at the end with resolved values

    Prerequisites:
      az login  (Azure CLI)
      — OR —
      Set AZURE_SUBSCRIPTION_ID + service principal env vars

.PARAMETER ResourceGroup
    Resource group name. Default: smp-forecast-iq-rg

.PARAMETER Location
    Azure region. Default: eastus

.PARAMETER Environment
    dev | staging | prod. Default: dev

.PARAMETER Subscription
    Override the active subscription ID.

.PARAMETER Prefix
    Short prefix for resource names. Default: smpfiq

.PARAMETER DetectedJson
    Path to resources.detected.json. Default: <script dir>\resources.detected.json

.PARAMETER DryRun
    Print planned actions without executing any Azure CLI commands.

.PARAMETER SkipOpenAI
    Do not create Azure OpenAI (useful when quota is unavailable).

.EXAMPLE
    .\infra\deploy_azure.ps1
    .\infra\deploy_azure.ps1 -ResourceGroup my-rg -Location swedencentral -DryRun
    .\infra\deploy_azure.ps1 -Environment prod -Subscription xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
#>

[CmdletBinding(SupportsShouldProcess)]
param (
    [string] $ResourceGroup = "smp-forecast-iq-rg",
    [string] $Location      = "eastus",
    [ValidateSet("dev","staging","prod")]
    [string] $Environment   = "dev",
    [string] $Subscription  = "",
    [string] $Prefix        = "smpfiq",
    [string] $DetectedJson  = "",
    [switch] $DryRun,
    [switch] $SkipOpenAI
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $DetectedJson) { $DetectedJson = Join-Path $ScriptDir "resources.detected.json" }
$EnvOutFile = Join-Path $ScriptDir ".env.azure"

# ── Logging helpers ───────────────────────────────────────────────────────────
function Write-Info    { param($m) Write-Host "[INFO]  $m" -ForegroundColor Cyan    }
function Write-Ok      { param($m) Write-Host "[OK]    $m" -ForegroundColor Green   }
function Write-Warn    { param($m) Write-Host "[WARN]  $m" -ForegroundColor Yellow  }
function Write-Err     { param($m) Write-Host "[ERROR] $m" -ForegroundColor Red     }
function Write-Section { param($m) Write-Host "`n── $m ──────────────────────────────────────" -ForegroundColor White }
function Write-DryRun  { param($m) Write-Host "[DRY-RUN] $m" -ForegroundColor DarkYellow }

# ── az wrapper — suppresses output and handles DryRun ────────────────────────
function Invoke-Az {
    param([string[]] $Arguments)
    if ($DryRun) {
        Write-DryRun "az $($Arguments -join ' ')"
        return $null
    }
    $result = az @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "az command failed (exit $LASTEXITCODE): $result"
    }
    return $result
}

# ── az returning JSON ─────────────────────────────────────────────────────────
function Invoke-AzJson {
    param([string[]] $Arguments)
    if ($DryRun) {
        Write-DryRun "az $($Arguments -join ' ') --output json"
        return $null
    }
    $rawArgs = $Arguments + @("--output", "json")
    $raw = az @rawArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az command failed: $raw" }
    try   { return $raw | ConvertFrom-Json }
    catch { return $null }
}

# ── Write key=value to .env.azure ────────────────────────────────────────────
function Write-Env {
    param([string]$Key, [string]$Value)
    "$Key=$Value" | Out-File -FilePath $EnvOutFile -Append -Encoding utf8
}

# ── Resource lookup from resources.detected.json ─────────────────────────────
# Returns a hashtable: @{ Action="REUSE"|"CREATE"; Name="..."; Rg="..." }
function Get-DetectedResource {
    param([string]$ArmType)
    if (-not (Test-Path $DetectedJson)) { return @{ Action = "CREATE" } }

    try {
        $data = Get-Content $DetectedJson -Raw -Encoding utf8 | ConvertFrom-Json
        $entry = $data.resources | Where-Object { $_.resource_type -eq $ArmType } | Select-Object -First 1
        if (-not $entry) { return @{ Action = "CREATE" } }

        if ($entry.can_reuse -eq $true -and $entry.name -ne "<not provisioned>") {
            return @{ Action = "REUSE"; Name = $entry.name; Rg = $entry.resource_group }
        }
        return @{ Action = "CREATE" }
    } catch {
        Write-Warn "Could not parse ${DetectedJson}: $_"
        return @{ Action = "CREATE" }
    }
}

# ── Computed resource names ───────────────────────────────────────────────────
$Suffix          = "${Prefix}-${Environment}"
$StorageName     = "${Prefix}st${Environment}".ToLower() -replace '[^a-z0-9]',''
$KeyVaultName    = "kv-${Suffix}"
$AppInsightsName = "ai-${Suffix}"
$LawName         = "law-${Suffix}"
$MlWorkspaceName = "mlw-${Suffix}"
$OpenAiName      = "oai-${Suffix}"
$AcrName         = "${Prefix}acr${Environment}".ToLower() -replace '[^a-z0-9]',''
$CaeName         = "cae-${Suffix}"
$BackendCaName   = "ca-backend-${Suffix}"
$SwaName         = "swa-${Suffix}"

# ── Tags ─────────────────────────────────────────────────────────────────────
$CurrentUser = try { (az account show --query user.name -o tsv 2>$null).Trim() } catch { "unknown" }
$TagArray = @(
    "Project=SMP-Forecast-IQ",
    "Demo=Energy-Market-Forecasting",
    "Owner=$CurrentUser",
    "CostControl=Ignore",
    "SecurityControl=Ignore",
    "Environment=$Environment"
)
$TagArgs = $TagArray   # passed as --tags $TagArgs to az resource create commands

# ── Subscription args ─────────────────────────────────────────────────────────
$SubArgs = @()
if ($Subscription) { $SubArgs = @("--subscription", $Subscription) }

# =============================================================================
# PREFLIGHT
# =============================================================================
Write-Section "Preflight"

# Validate Azure CLI
if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    Write-Err "Azure CLI not found. Install: https://aka.ms/installazurecliwindows"
    exit 1
}

$AccountInfo = try { Invoke-AzJson (@("account","show") + $SubArgs) } catch { $null }
if (-not $AccountInfo) {
    Write-Err "Not logged in. Run: az login"
    exit 1
}

$SubscriptionId = $AccountInfo.id
$TenantId       = $AccountInfo.tenantId
$SubName        = $AccountInfo.name

Write-Info "Subscription : $SubName ($SubscriptionId)"
Write-Info "Tenant       : $TenantId"
Write-Info "Location     : $Location"
Write-Info "Environment  : $Environment"
Write-Info "Dry run      : $($DryRun.IsPresent)"
if (Test-Path $DetectedJson) { Write-Info "Detected JSON: $DetectedJson" }
else                          { Write-Warn "resources.detected.json not found — all resources will be created" }

# Initialise .env.azure
"# Generated by deploy_azure.ps1 — $(Get-Date -Format 'yyyy-MM-dd HH:mm') UTC" | Out-File $EnvOutFile -Encoding utf8
"# Do NOT commit this file to source control" | Out-File $EnvOutFile -Append -Encoding utf8
"" | Out-File $EnvOutFile -Append -Encoding utf8
Write-Env "AZURE_SUBSCRIPTION_ID" $SubscriptionId
Write-Env "AZURE_TENANT_ID"       $TenantId
Write-Env "AZURE_LOCATION"        $Location
Write-Env "AZURE_ENVIRONMENT"     $Environment

# =============================================================================
# 1. RESOURCE GROUP
# =============================================================================
Write-Section "1 · Resource Group"

$rgExists = az group show --name $ResourceGroup @SubArgs 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Ok "Resource group already exists: $ResourceGroup"
} else {
    Write-Info "Creating resource group: $ResourceGroup"
    Invoke-Az (@("group","create","--name",$ResourceGroup,"--location",$Location,
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $ResourceGroup"
}
Write-Env "AZURE_RESOURCE_GROUP" $ResourceGroup

# =============================================================================
# 2. LOG ANALYTICS WORKSPACE
# =============================================================================
Write-Section "2 · Log Analytics Workspace"

$dr = Get-DetectedResource "Microsoft.OperationalInsights/workspaces"
if ($dr.Action -eq "CREATE") {
    Write-Info "Creating Log Analytics workspace: $LawName"
    Invoke-Az (@("monitor","log-analytics","workspace","create",
                 "--resource-group",$ResourceGroup,"--workspace-name",$LawName,
                 "--location",$Location,"--retention-time","30",
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $LawName"
    $LawRg = $ResourceGroup
} else {
    $LawName = $dr.Name; $LawRg = $dr.Rg
    Write-Ok "Reusing Log Analytics workspace: $LawName ($LawRg)"
}

$LawId = try {
    (Invoke-AzJson @("monitor","log-analytics","workspace","show",
                     "--resource-group",$LawRg,"--workspace-name",$LawName,
                     "--query","id") + $SubArgs).Trim('"')
} catch { "" }

Write-Env "LOG_ANALYTICS_WORKSPACE_NAME" $LawName
Write-Env "LOG_ANALYTICS_WORKSPACE_ID"   $LawId

# =============================================================================
# 3. APPLICATION INSIGHTS
# =============================================================================
Write-Section "3 · Application Insights"

$dr = Get-DetectedResource "Microsoft.Insights/components"
if ($dr.Action -eq "CREATE") {
    Write-Info "Creating Application Insights: $AppInsightsName"
    Invoke-Az (@("monitor","app-insights","component","create",
                 "--app",$AppInsightsName,"--resource-group",$ResourceGroup,
                 "--location",$Location,"--kind","web",
                 "--workspace",$LawId,
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $AppInsightsName"
    $AiName = $AppInsightsName; $AiRg = $ResourceGroup
} else {
    $AiName = $dr.Name; $AiRg = $dr.Rg
    Write-Ok "Reusing Application Insights: $AiName ($AiRg)"
}

$AiConn = try {
    (az monitor app-insights component show `
        --app $AiName --resource-group $AiRg @SubArgs `
        --query connectionString -o tsv 2>$null).Trim()
} catch { "" }

Write-Env "APPLICATIONINSIGHTS_NAME"              $AiName
Write-Env "APPLICATIONINSIGHTS_CONNECTION_STRING" $AiConn

# =============================================================================
# 4. STORAGE ACCOUNT (ADLS Gen2)
# =============================================================================
Write-Section "4 · Storage Account (ADLS Gen2)"

$dr = Get-DetectedResource "Microsoft.Storage/storageAccounts"
if ($dr.Action -eq "CREATE") {
    Write-Info "Creating storage account: $StorageName"
    Invoke-Az (@("storage","account","create",
                 "--name",$StorageName,"--resource-group",$ResourceGroup,
                 "--location",$Location,"--sku","Standard_LRS","--kind","StorageV2",
                 "--enable-hierarchical-namespace","true",
                 "--https-only","true","--min-tls-version","TLS1_2",
                 "--allow-blob-public-access","false",
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $StorageName"
    $StName = $StorageName; $StRg = $ResourceGroup
} else {
    $StName = $dr.Name; $StRg = $dr.Rg
    Write-Ok "Reusing storage account: $StName ($StRg)"
}

Write-Env "AZURE_STORAGE_ACCOUNT_NAME"   $StName
Write-Env "AZURE_STORAGE_RESOURCE_GROUP" $StRg
Write-Warn "Use Managed Identity for storage access; connection string intentionally omitted."

# =============================================================================
# 5. KEY VAULT
# =============================================================================
Write-Section "5 · Key Vault"

$dr = Get-DetectedResource "Microsoft.KeyVault/vaults"
if ($dr.Action -eq "CREATE") {
    Write-Info "Creating Key Vault: $KeyVaultName"
    Invoke-Az (@("keyvault","create",
                 "--name",$KeyVaultName,"--resource-group",$ResourceGroup,
                 "--location",$Location,
                 "--enable-rbac-authorization","true",
                 "--enable-soft-delete","true","--retention-days","7",
                 "--sku","standard",
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $KeyVaultName"
    $KvName = $KeyVaultName; $KvRg = $ResourceGroup
} else {
    $KvName = $dr.Name; $KvRg = $dr.Rg
    Write-Ok "Reusing Key Vault: $KvName ($KvRg)"
}

$KvUri = try {
    (az keyvault show --name $KvName --resource-group $KvRg @SubArgs `
        --query properties.vaultUri -o tsv 2>$null).Trim()
} catch { "" }

Write-Env "AZURE_KEY_VAULT_NAME" $KvName
Write-Env "AZURE_KEY_VAULT_URI"  $KvUri

# =============================================================================
# 6. AZURE MACHINE LEARNING WORKSPACE
# =============================================================================
Write-Section "6 · Azure Machine Learning Workspace"

$dr = Get-DetectedResource "Microsoft.MachineLearningServices/workspaces"
if ($dr.Action -eq "CREATE") {
    Write-Info "Creating Azure ML workspace: $MlWorkspaceName"

    $StId = try {
        (az storage account show --name $StName --resource-group $StRg @SubArgs `
            --query id -o tsv 2>$null).Trim()
    } catch { "" }
    $AiId = try {
        (az monitor app-insights component show --app $AiName --resource-group $AiRg @SubArgs `
            --query id -o tsv 2>$null).Trim()
    } catch { "" }
    $KvIdForMl = try {
        (az keyvault show --name $KvName --resource-group $KvRg @SubArgs `
            --query id -o tsv 2>$null).Trim()
    } catch { "" }

    Invoke-Az (@("ml","workspace","create",
                 "--name",$MlWorkspaceName,"--resource-group",$ResourceGroup,
                 "--location",$Location,
                 "--storage-account",$StId,
                 "--application-insights",$AiId,
                 "--keyvault",$KvIdForMl,
                 "--identity-type","SystemAssigned",
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $MlWorkspaceName"
    $MlName = $MlWorkspaceName; $MlRg = $ResourceGroup
} else {
    $MlName = $dr.Name; $MlRg = $dr.Rg
    Write-Ok "Reusing ML workspace: $MlName ($MlRg)"
}

Write-Env "AZURE_ML_WORKSPACE"      $MlName
Write-Env "AZURE_ML_RESOURCE_GROUP" $MlRg

# =============================================================================
# 7. AZURE OPENAI
# =============================================================================
Write-Section "7 · Azure OpenAI"

$dr     = Get-DetectedResource "Microsoft.CognitiveServices/accounts"
$OaiName = ""
$OaiRg   = ""

if ($dr.Action -eq "CREATE" -and -not $SkipOpenAI) {
    Write-Info "Creating Azure OpenAI account: $OpenAiName"
    try {
        Invoke-Az (@("cognitiveservices","account","create",
                     "--name",$OpenAiName,"--resource-group",$ResourceGroup,
                     "--location",$Location,"--kind","OpenAI","--sku","S0",
                     "--tags") + $TagArray + $SubArgs + @("--output","none","--yes")) | Out-Null
        Write-Ok "Created: $OpenAiName"
        $OaiName = $OpenAiName; $OaiRg = $ResourceGroup
    } catch {
        Write-Warn "Azure OpenAI creation failed: $_"
        Write-Warn "Try -Location swedencentral or request quota at https://aka.ms/oai/access"
    }
} elseif ($dr.Action -eq "REUSE") {
    $OaiName = $dr.Name; $OaiRg = $dr.Rg
    Write-Ok "Reusing Azure OpenAI: $OaiName ($OaiRg)"
} else {
    Write-Info "Skipping Azure OpenAI (-SkipOpenAI)"
}

$OaiEndpoint = ""
if ($OaiName) {
    $OaiEndpoint = try {
        (az cognitiveservices account show --name $OaiName --resource-group $OaiRg @SubArgs `
            --query properties.endpoint -o tsv 2>$null).Trim()
    } catch { "" }
    Write-Warn "Azure OpenAI key not written to .env — store in Key Vault and reference via Managed Identity."
}
Write-Env "AZURE_OPENAI_NAME"     $OaiName
Write-Env "AZURE_OPENAI_ENDPOINT" $OaiEndpoint

# =============================================================================
# 8. CONTAINER REGISTRY
# =============================================================================
Write-Section "8 · Azure Container Registry"

$acrExists = az acr show --name $AcrName --resource-group $ResourceGroup @SubArgs 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Ok "ACR already exists: $AcrName"
} else {
    Write-Info "Creating Container Registry: $AcrName"
    Invoke-Az (@("acr","create",
                 "--name",$AcrName,"--resource-group",$ResourceGroup,
                 "--location",$Location,"--sku","Basic","--admin-enabled","false",
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $AcrName"
}

$AcrServer = try {
    (az acr show --name $AcrName --resource-group $ResourceGroup @SubArgs `
        --query loginServer -o tsv 2>$null).Trim()
} catch { "$AcrName.azurecr.io" }

Write-Env "AZURE_CONTAINER_REGISTRY_NAME"   $AcrName
Write-Env "AZURE_CONTAINER_REGISTRY_SERVER" $AcrServer

# =============================================================================
# 9. CONTAINER APPS ENVIRONMENT
# =============================================================================
Write-Section "9 · Container Apps Environment"

$dr = Get-DetectedResource "Microsoft.App/managedEnvironments"
if ($dr.Action -eq "CREATE") {
    Write-Info "Creating Container Apps environment: $CaeName"
    Invoke-Az (@("containerapp","env","create",
                 "--name",$CaeName,"--resource-group",$ResourceGroup,
                 "--location",$Location,
                 "--logs-workspace-id",$LawId,
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $CaeName"
    $CaeNameFinal = $CaeName; $CaeRg = $ResourceGroup
} else {
    $CaeNameFinal = $dr.Name; $CaeRg = $dr.Rg
    Write-Ok "Reusing Container Apps environment: $CaeNameFinal ($CaeRg)"
}

Write-Env "CONTAINER_APPS_ENV_NAME" $CaeNameFinal
Write-Env "CONTAINER_APPS_ENV_RG"   $CaeRg

# =============================================================================
# 10. BACKEND — Azure Container App (FastAPI)
# =============================================================================
Write-Section "10 · Backend Container App"

$caExists = az containerapp show --name $BackendCaName --resource-group $ResourceGroup @SubArgs 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Ok "Backend Container App already exists: $BackendCaName"
} else {
    Write-Info "Creating backend Container App: $BackendCaName"
    Invoke-Az (@("containerapp","create",
                 "--name",$BackendCaName,"--resource-group",$ResourceGroup,
                 "--environment",$CaeNameFinal,
                 "--image","mcr.microsoft.com/azuredocs/containerapps-helloworld:latest",
                 "--target-port","8000","--ingress","external",
                 "--min-replicas","0","--max-replicas","3",
                 "--cpu","0.5","--memory","1Gi",
                 "--system-assigned",
                 "--env-vars",
                     "DEMO_MODE=true",
                     "APP_VERSION=0.1.0",
                     "AZURE_KEY_VAULT_URI=$KvUri",
                     "APPLICATIONINSIGHTS_CONNECTION_STRING=$AiConn",
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $BackendCaName (placeholder image)"
    Write-Warn "Update the image after building: az containerapp update --image <acr>/<image>:<tag>"
}

# Grant backend MI: Key Vault Secrets User
$BackendPrincipal = try {
    (az containerapp show --name $BackendCaName --resource-group $ResourceGroup @SubArgs `
        --query identity.principalId -o tsv 2>$null).Trim()
} catch { "" }

$KvIdFull = try {
    (az keyvault show --name $KvName --resource-group $KvRg @SubArgs `
        --query id -o tsv 2>$null).Trim()
} catch { "" }

if ($BackendPrincipal -and $KvIdFull) {
    Write-Info "Granting backend MI Key Vault Secrets User role..."
    try {
        Invoke-Az @("role","assignment","create",
                    "--assignee-object-id",$BackendPrincipal,
                    "--assignee-principal-type","ServicePrincipal",
                    "--role","Key Vault Secrets User",
                    "--scope",$KvIdFull,
                    "--output","none") | Out-Null
    } catch { Write-Warn "Role assignment skipped (may already exist)." }
}

# Grant backend MI: AcrPull
$AcrId = try {
    (az acr show --name $AcrName --resource-group $ResourceGroup @SubArgs `
        --query id -o tsv 2>$null).Trim()
} catch { "" }

if ($BackendPrincipal -and $AcrId) {
    Write-Info "Granting backend MI AcrPull role..."
    try {
        Invoke-Az @("role","assignment","create",
                    "--assignee-object-id",$BackendPrincipal,
                    "--assignee-principal-type","ServicePrincipal",
                    "--role","AcrPull",
                    "--scope",$AcrId,
                    "--output","none") | Out-Null
    } catch { Write-Warn "AcrPull role assignment skipped (may already exist)." }
}

$BackendFqdn = try {
    (az containerapp show --name $BackendCaName --resource-group $ResourceGroup @SubArgs `
        --query properties.configuration.ingress.fqdn -o tsv 2>$null).Trim()
} catch { "" }

Write-Env "BACKEND_CONTAINER_APP_NAME" $BackendCaName
Write-Env "BACKEND_URL"                "https://$BackendFqdn"

# =============================================================================
# 11. FRONTEND — Azure Static Web App
# =============================================================================
Write-Section "11 · Frontend Static Web App"

$dr = Get-DetectedResource "Microsoft.Web/staticSites"
if ($dr.Action -eq "CREATE") {
    Write-Info "Creating Static Web App: $SwaName"
    Invoke-Az (@("staticwebapp","create",
                 "--name",$SwaName,"--resource-group",$ResourceGroup,
                 "--location",$Location,"--sku","Free",
                 "--tags") + $TagArray + $SubArgs + @("--output","none")) | Out-Null
    Write-Ok "Created: $SwaName"
    $SwaNameFinal = $SwaName; $SwaRg = $ResourceGroup
} else {
    $SwaNameFinal = $dr.Name; $SwaRg = $dr.Rg
    Write-Ok "Reusing Static Web App: $SwaNameFinal ($SwaRg)"
}

$SwaUrl = try {
    (az staticwebapp show --name $SwaNameFinal --resource-group $SwaRg @SubArgs `
        --query defaultHostname -o tsv 2>$null).Trim()
} catch { "" }

Write-Env "STATIC_WEB_APP_NAME" $SwaNameFinal
Write-Env "FRONTEND_URL"        "https://$SwaUrl"

# Update backend CORS
if ($SwaUrl) {
    Write-Info "Updating backend CORS to allow frontend: https://$SwaUrl"
    try {
        Invoke-Az @("containerapp","update",
                    "--name",$BackendCaName,"--resource-group",$ResourceGroup,
                    "--set-env-vars","CORS_ORIGINS=https://$SwaUrl,http://localhost:3000",
                    "--output","none") + $SubArgs | Out-Null
    } catch { Write-Warn "CORS update skipped" }
}

# =============================================================================
# 12. FINALISE
# =============================================================================
Write-Section "12 · Finalise"

Write-Env "NEXT_PUBLIC_API_BASE_URL" "https://$BackendFqdn"

Write-Ok ".env.azure written to: $EnvOutFile"
Write-Warn "Do NOT commit .env.azure to source control — add it to .gitignore"

Write-Host ""
Write-Host ("=" * 59) -ForegroundColor White
Write-Host "  Deployment Summary — SMP Forecast IQ" -ForegroundColor White
Write-Host ("=" * 59) -ForegroundColor White
@(
    @("Resource Group:",         $ResourceGroup),
    @("Storage Account:",        $StName),
    @("Key Vault:",              $KvName),
    @("App Insights:",           $AiName),
    @("Log Analytics:",          $LawName),
    @("ML Workspace:",           $MlName),
    @("Container Registry:",     $AcrName),
    @("Container Apps Env:",     $CaeNameFinal),
    @("Backend URL:",            "https://$BackendFqdn"),
    @("Frontend URL:",           "https://$SwaUrl")
) | ForEach-Object {
    Write-Host ("  {0,-36} {1}" -f $_[0], $_[1])
}
if ($OaiName) {
    Write-Host ("  {0,-36} {1}" -f "Azure OpenAI:", $OaiName)
}
Write-Host ("=" * 59) -ForegroundColor White
Write-Host ""
Write-Ok "Done. Next steps:"
Write-Host "  1. Build & push image  : docker build backend/ -t $AcrServer/smp-forecast-backend:latest"
Write-Host "  2. Push image          : az acr login --name $AcrName ; docker push $AcrServer/smp-forecast-backend:latest"
Write-Host "  3. Update backend image: az containerapp update --name $BackendCaName --resource-group $ResourceGroup --image $AcrServer/smp-forecast-backend:latest"
Write-Host "  4. Deploy frontend     : az staticwebapp deploy --name $SwaNameFinal --app-location frontend/ --output-location .next"
Write-Host "  5. Generate demo data  : python ml/generate_synthetic_energy_data.py"
Write-Host ""
