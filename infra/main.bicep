// ─────────────────────────────────────────────────────────────────────────────
// main.bicep — SMP Forecast IQ Azure infrastructure
//
// Resources provisioned:
//   - Azure Container Apps (backend FastAPI)
//   - Azure Container Registry
//   - Azure Static Web App (frontend Next.js)
//   - Azure ML Workspace
//   - Azure Storage Account (data lake + model artifacts)
//   - Log Analytics Workspace + Application Insights
//   - Key Vault (secrets management)
//
// Usage:
//   az deployment group create \
//     --resource-group smp-forecast-iq-rg \
//     --template-file main.bicep \
//     --parameters @parameters.json
// ─────────────────────────────────────────────────────────────────────────────

targetScope = 'resourceGroup'

@description('Azure region for all resources')
param location string = resourceGroup().location

@description('Environment tag (dev, staging, prod)')
@allowed(['dev', 'staging', 'prod'])
param environment string = 'dev'

@description('Project prefix used in all resource names')
param projectPrefix string = 'smpfiq'

@description('Container image tag to deploy')
param containerImageTag string = 'latest'

// ─── Variables ────────────────────────────────────────────────────────────────

var suffix = '${projectPrefix}-${environment}'
var tags = {
  project: 'smp-forecast-iq'
  environment: environment
  managedBy: 'bicep'
}

// ─── Log Analytics Workspace ──────────────────────────────────────────────────

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'law-${suffix}'
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

// ─── Application Insights ─────────────────────────────────────────────────────

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'ai-${suffix}'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
  }
}

// ─── Key Vault ────────────────────────────────────────────────────────────────

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-${suffix}'
  location: location
  tags: tags
  properties: {
    sku: {
      family: 'A'
      name: 'standard'
    }
    tenantId: subscription().tenantId
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
    // TODO: Add network ACLs for production (restrict to VNet)
  }
}

// ─── Storage Account ──────────────────────────────────────────────────────────

resource storageAccount 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: 'st${projectPrefix}${environment}'
  location: location
  tags: tags
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false    // Security: no anonymous access
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    isHnsEnabled: true              // Hierarchical namespace for Data Lake Gen2
  }
}

resource dataContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-01-01' = {
  name: '${storageAccount.name}/default/smp-forecast-data'
  properties: {
    publicAccess: 'None'
  }
}

resource modelArtifactsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-01-01' = {
  name: '${storageAccount.name}/default/model-artifacts'
  properties: {
    publicAccess: 'None'
  }
}

// ─── Container Registry ───────────────────────────────────────────────────────

resource containerRegistry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'acr${projectPrefix}${environment}'
  location: location
  tags: tags
  sku: {
    name: 'Basic'  // TODO: Upgrade to Premium for geo-replication in prod
  }
  properties: {
    adminUserEnabled: false  // Security: use managed identity, not admin password
  }
}

// ─── Container Apps Environment ───────────────────────────────────────────────

resource containerAppsEnv 'Microsoft.App/managedEnvironments@2023-11-02-preview' = {
  name: 'cae-${suffix}'
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
  }
}

// ─── Backend Container App (FastAPI) ─────────────────────────────────────────

resource backendApp 'Microsoft.App/containerApps@2023-11-02-preview' = {
  name: 'ca-backend-${suffix}'
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    managedEnvironmentId: containerAppsEnv.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8000
        transport: 'http'
        corsPolicy: {
          allowedOrigins: ['https://${staticWebApp.properties.defaultHostname}']
          allowedMethods: ['GET', 'POST', 'OPTIONS']
          allowedHeaders: ['*']
        }
      }
      registries: [
        {
          server: containerRegistry.properties.loginServer
          identity: 'system'
        }
      ]
      secrets: [
        {
          name: 'appinsights-connection-string'
          value: appInsights.properties.ConnectionString
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'backend'
          // TODO: Replace with actual ACR image path after build
          image: '${containerRegistry.properties.loginServer}/smp-forecast-backend:${containerImageTag}'
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'DEMO_MODE', value: 'true' }
            { name: 'APP_VERSION', value: '0.1.0' }
            { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', secretRef: 'appinsights-connection-string' }
            // TODO: Add AZURE_ML_ENDPOINT_URL and AZURE_ML_ENDPOINT_KEY secrets
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 3
        rules: [
          {
            name: 'http-scaling'
            http: {
              metadata: {
                concurrentRequests: '10'
              }
            }
          }
        ]
      }
    }
  }
}

// ─── Azure Static Web App (Frontend) ─────────────────────────────────────────

resource staticWebApp 'Microsoft.Web/staticSites@2023-01-01' = {
  name: 'swa-${suffix}'
  location: location  // TODO: Check SWA available regions — not all support all locations
  tags: tags
  sku: {
    name: 'Free'  // TODO: Upgrade to Standard for custom auth, private endpoints
    tier: 'Free'
  }
  properties: {
    // TODO: Wire up GitHub Actions deployment workflow
    // repositoryUrl: 'https://github.com/your-org/smp-forecast-iq'
    // branch: 'main'
    buildProperties: {
      appLocation: '/frontend'
      outputLocation: '.next'
      appBuildCommand: 'npm run build'
    }
  }
}

// ─── Azure ML Workspace ───────────────────────────────────────────────────────

resource mlWorkspace 'Microsoft.MachineLearningServices/workspaces@2024-04-01' = {
  name: 'mlw-${suffix}'
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    friendlyName: 'SMP Forecast IQ — ML Workspace'
    storageAccount: storageAccount.id
    keyVault: keyVault.id
    applicationInsights: appInsights.id
    containerRegistry: containerRegistry.id
    // TODO: Enable public network access restriction for production
  }
}

// ─── Outputs ──────────────────────────────────────────────────────────────────

output backendUrl string = 'https://${backendApp.properties.configuration.ingress.fqdn}'
output frontendUrl string = 'https://${staticWebApp.properties.defaultHostname}'
output containerRegistryLoginServer string = containerRegistry.properties.loginServer
output storageAccountName string = storageAccount.name
output mlWorkspaceName string = mlWorkspace.name
output keyVaultName string = keyVault.name
