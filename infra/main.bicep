// Infraestructura del SDLC Agent Loop en Azure (piloto, una instancia).
// Ver docs/despliegue-azure.md. Se despliega con infra/deploy.sh (provision).
//
// Crea: Log Analytics + Application Insights, Container Registry, Storage
// Account con 3 shares de Azure Files (artifacts, vault, data), Key Vault,
// PostgreSQL Flexible Server (solo Entra ID), App Service Plan Linux y Web App
// for Containers con identidad administrada, Easy Auth (Entra ID), montajes de
// Azure Files, App Settings y roles RBAC.
//
// NO crea (se usan existentes): el recurso de Microsoft Foundry con su
// despliegue de modelo, y el App Registration de Entra ID (lo crea
// `deploy.sh entra-app` o el equipo de identidad).

targetScope = 'resourceGroup'

@description('Prefijo de los nombres de recursos (minúsculas y guiones).')
@minLength(3)
@maxLength(12)
param namePrefix string = 'sdlcagent'

@description('Ambiente: dev, test o prod. Va en los nombres y en los tags.')
@allowed(['dev', 'test', 'prod'])
param environmentName string = 'dev'

param location string = resourceGroup().location

@description('Tags de costo y dueño que se agregan a todos los recursos.')
param tags object = {}

@description('SKU del App Service Plan (Linux). P1v3 recomendado: corridas largas en hilos.')
param appServiceSku string = 'P1v3'

@description('Tag de la imagen sdlc-agent en el ACR. deploy.sh la actualiza en cada despliegue.')
param imageTag string = 'latest'

@description('Redundancia del Storage Account (ZRS en prod si la región lo soporta).')
@allowed(['Standard_LRS', 'Standard_ZRS', 'Standard_GRS'])
param storageSku string = 'Standard_LRS'

// --- Microsoft Foundry (existente) ---
@description('Endpoint del recurso de Foundry: https://<recurso>.openai.azure.com o https://<recurso>.services.ai.azure.com')
param foundryEndpoint string

@description('Nombre del DESPLIEGUE del modelo en Foundry (va en LLM_MODEL).')
param foundryDeployment string

@description('Versión de la API de Foundry. Vacío = la default del código.')
param foundryApiVersion string = ''

@description('Nombre del recurso de Foundry (Azure AI Services), para darle el rol a la identidad de la Web App. Vacío = asignar el rol a mano.')
param foundryAccountName string = ''

@description('Resource group del recurso de Foundry (si está en otro). Vacío = este mismo.')
param foundryResourceGroup string = ''

// --- Entra ID (Easy Auth) ---
@description('Client ID (Application ID) del App Registration de Entra ID.')
param entraClientId string

@description('Tenant de Entra ID.')
param entraTenantId string = tenant().tenantId

@description('Rol de app (o grupo) de Entra ID que identifica a los admin.')
param adminRole string = 'SDLC.Admin'

// --- PostgreSQL ---
@description('true = PostgreSQL Flexible Server (recomendado). false = SQLite sobre Azure Files (piloto chico).')
param usePostgres bool = true

@description('SKU de PostgreSQL: Standard_B2s (Burstable, piloto) o Standard_D2ds_v5 (GeneralPurpose, prod).')
param postgresSku string = 'Standard_B2s'

@allowed(['Burstable', 'GeneralPurpose', 'MemoryOptimized'])
param postgresTier string = 'Burstable'

param postgresStorageGb int = 32

@description('Object ID de Entra ID de quien despliega: queda como admin de PostgreSQL (para migrar datos). Vacío = solo la Web App.')
param postgresDeployerObjectId string = ''

@description('UPN (o nombre del grupo) de ese admin, tal como se usará como usuario de PostgreSQL.')
param postgresDeployerName string = ''

@allowed(['User', 'Group', 'ServicePrincipal'])
param postgresDeployerType string = 'User'

// --- Aplicación ---
@description('Corridas simultáneas en total. Ajustar según la cuota (TPM) del despliegue en Foundry.')
@minValue(1)
param maxConcurrentRuns int = 4

@description('Secretos de Key Vault expuestos como variables de entorno: [{ env: "GITHUB_TOKEN", secret: "github-token" }]. Solo secretos que ya existan en el Key Vault.')
param keyVaultSecretSettings array = []

@description('Variables de entorno extra, no secretas: { "JIRA_PROJECT_KEY": "SDLC" }.')
param extraAppSettings object = {}

var suffix = uniqueString(resourceGroup().id)
var baseName = '${namePrefix}-${environmentName}'
var allTags = union(tags, { app: 'sdlc-agent-loop', environment: environmentName })
var imageName = 'sdlc-agent'
var shares = ['artifacts', 'vault', 'data']
var entraSecretSettingName = 'MICROSOFT_PROVIDER_AUTHENTICATION_SECRET'
var entraSecretName = 'entra-client-secret'
var webAppName = 'app-${baseName}-${suffix}'
var postgresDatabase = 'sdlc'

// IDs de roles integrados
var roleAcrPull = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var roleKeyVaultSecretsUser = '4633458b-17de-408a-b874-0445c86b69e6'

// ---------------- Observabilidad ----------------
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${baseName}'
  location: location
  tags: allTags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${baseName}'
  location: location
  tags: allTags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
  }
}

// ---------------- Registro de imágenes ----------------
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: take('cr${replace(namePrefix, '-', '')}${environmentName}${suffix}', 50)
  location: location
  tags: allTags
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false
  }
}

// ---------------- Almacenamiento (Azure Files) ----------------
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: take('st${replace(namePrefix, '-', '')}${environmentName}${suffix}', 24)
  location: location
  tags: allTags
  sku: { name: storageSku }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    // App Service monta Azure Files con la clave de la cuenta
    allowSharedKeyAccess: true
  }
}

resource fileService 'Microsoft.Storage/storageAccounts/fileServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    shareDeleteRetentionPolicy: { enabled: true, days: 14 }
  }
}

resource fileShares 'Microsoft.Storage/storageAccounts/fileServices/shares@2023-05-01' = [
  for share in shares: {
    parent: fileService
    name: share
    properties: {
      shareQuota: share == 'artifacts' ? 100 : 20
    }
  }
]

// ---------------- Secretos ----------------
resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: take('kv-${namePrefix}-${environmentName}-${suffix}', 24)
  location: location
  tags: allTags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 30
    enablePurgeProtection: environmentName == 'prod' ? true : null
  }
}

// ---------------- Base de datos ----------------
// Solo Entra ID (sin contraseñas): la Web App entra con su identidad administrada.
resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = if (usePostgres) {
  name: 'psql-${baseName}-${suffix}'
  location: location
  tags: allTags
  sku: {
    name: postgresSku
    tier: postgresTier
  }
  properties: {
    version: '16'
    storage: { storageSizeGB: postgresStorageGb, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: environmentName == 'prod' ? 14 : 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    authConfig: {
      activeDirectoryAuth: 'Enabled'
      passwordAuth: 'Disabled'
      tenantId: subscription().tenantId
    }
    network: { publicNetworkAccess: 'Enabled' }
  }
}

// Acceso desde servicios de Azure (la Web App). Para red privada: VNet + Private Endpoint.
resource postgresAzureAccess 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = if (usePostgres) {
  parent: postgres
  name: 'AllowAzureServices'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
}

resource postgresDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = if (usePostgres) {
  parent: postgres
  name: postgresDatabase
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [postgresAzureAccess]
}

// ---------------- Hosting ----------------
resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'asp-${baseName}'
  location: location
  tags: allTags
  kind: 'linux'
  sku: {
    name: appServiceSku
    capacity: 1 // una sola instancia: eventos SSE y corridas activas viven en memoria
  }
  properties: {
    reserved: true
  }
}

var kvRef = '@Microsoft.KeyVault(VaultName=${keyVault.name};SecretName='

var baseAppSettings = {
  WEBSITES_PORT: '8200'
  WEBSITES_ENABLE_APP_SERVICE_STORAGE: 'false'
  // el contenedor tarda en arrancar la primera vez (imagen grande)
  WEBSITES_CONTAINER_START_TIME_LIMIT: '600'
  APPLICATIONINSIGHTS_CONNECTION_STRING: appInsights.properties.ConnectionString
  // Easy Auth: secreto del App Registration, desde Key Vault
  '${entraSecretSettingName}': '${kvRef}${entraSecretName})'
  SDLC_AUTH_MODE: 'easyauth'
  SDLC_ADMIN_ROLE: adminRole
  // SQLite sobre Azure Files: sin WAL (ver storage/db.py). PostgreSQL: etapa 2 del plan.
  SDLC_SQLITE_JOURNAL_MODE: 'DELETE'
  SDLC_DB_PATH: '/app/data/app.db'
  KG_VAULT_DIR: '/app/vault'
  LLM_PROVIDER: 'azure_foundry'
  LLM_MODEL: foundryDeployment
  AZURE_FOUNDRY_ENDPOINT: foundryEndpoint
  AZURE_FOUNDRY_API_VERSION: foundryApiVersion
  MAX_CONCURRENT_RUNS: string(maxConcurrentRuns)
  // no ejecutar en el servidor código generado por el LLM
  SHARED_ALLOW_SANDBOX: '0'
}

var postgresAppSettings = usePostgres
  ? {
      // usuario = nombre del admin de Entra ID (la identidad de la Web App); sin contraseña: token
      DATABASE_URL: 'postgresql://${webAppName}@${postgres.properties.fullyQualifiedDomainName}:5432/${postgresDatabase}?sslmode=require'
    }
  : {}

var secretAppSettings = toObject(keyVaultSecretSettings, s => s.env, s => '${kvRef}${s.secret})')

resource web 'Microsoft.Web/sites@2023-12-01' = {
  name: webAppName
  location: location
  tags: allTags
  kind: 'app,linux,container'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    clientAffinityEnabled: false
    keyVaultReferenceIdentity: 'SystemAssigned'
    siteConfig: {
      linuxFxVersion: 'DOCKER|${acr.properties.loginServer}/${imageName}:${imageTag}'
      acrUseManagedIdentityCreds: true
      alwaysOn: true
      healthCheckPath: '/api/health'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      http20Enabled: true
      appSettings: [
        for item in items(union(baseAppSettings, postgresAppSettings, extraAppSettings, secretAppSettings)): {
          name: item.key
          value: item.value
        }
      ]
      azureStorageAccounts: {
        artifacts: {
          type: 'AzureFiles'
          accountName: storage.name
          shareName: 'artifacts'
          mountPath: '/app/artifacts'
          accessKey: storage.listKeys().keys[0].value
        }
        vault: {
          type: 'AzureFiles'
          accountName: storage.name
          shareName: 'vault'
          mountPath: '/app/vault'
          accessKey: storage.listKeys().keys[0].value
        }
        data: {
          type: 'AzureFiles'
          accountName: storage.name
          shareName: 'data'
          mountPath: '/app/data'
          accessKey: storage.listKeys().keys[0].value
        }
      }
    }
  }
  dependsOn: [fileShares]
}

// Easy Auth con Entra ID: nadie llega a la app sin iniciar sesión.
resource webAuth 'Microsoft.Web/sites/config@2023-12-01' = {
  parent: web
  name: 'authsettingsV2'
  properties: {
    platform: { enabled: true }
    globalValidation: {
      requireAuthentication: true
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          openIdIssuer: '${environment().authentication.loginEndpoint}${entraTenantId}/v2.0'
          clientId: entraClientId
          clientSecretSettingName: entraSecretSettingName
        }
        validation: {
          allowedAudiences: ['api://${entraClientId}', entraClientId]
        }
      }
    }
    login: {
      tokenStore: { enabled: true }
    }
    httpSettings: {
      requireHttps: true
    }
  }
}

// Logs del contenedor y HTTP a Log Analytics
resource webDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-log-analytics'
  scope: web
  properties: {
    workspaceId: logs.id
    logs: [
      { category: 'AppServiceConsoleLogs', enabled: true }
      { category: 'AppServiceHTTPLogs', enabled: true }
      { category: 'AppServicePlatformLogs', enabled: true }
    ]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

// Admins de Entra ID en PostgreSQL: la Web App y, opcional, quien despliega.
// Uno después del otro: el servidor no acepta dos cambios de admin a la vez.
resource postgresAppAdmin 'Microsoft.DBforPostgreSQL/flexibleServers/administrators@2024-08-01' = if (usePostgres) {
  parent: postgres
  name: web.identity.principalId
  properties: {
    principalType: 'ServicePrincipal'
    principalName: webAppName
    tenantId: subscription().tenantId
  }
  dependsOn: [postgresDb]
}

resource postgresDeployerAdmin 'Microsoft.DBforPostgreSQL/flexibleServers/administrators@2024-08-01' = if (usePostgres && !empty(postgresDeployerObjectId)) {
  parent: postgres
  name: empty(postgresDeployerObjectId) ? 'none' : postgresDeployerObjectId
  properties: {
    principalType: postgresDeployerType
    principalName: postgresDeployerName
    tenantId: subscription().tenantId
  }
  dependsOn: [postgresAppAdmin]
}

// ---------------- RBAC de la identidad administrada ----------------
resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, web.id, roleAcrPull)
  scope: acr
  properties: {
    principalId: web.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleAcrPull)
  }
}

resource kvSecretsUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, web.id, roleKeyVaultSecretsUser)
  scope: keyVault
  properties: {
    principalId: web.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleKeyVaultSecretsUser)
  }
}

module foundryRole 'modules/foundry-role.bicep' = if (!empty(foundryAccountName)) {
  name: 'foundry-role-${environmentName}'
  scope: resourceGroup(empty(foundryResourceGroup) ? resourceGroup().name : foundryResourceGroup)
  params: {
    foundryAccountName: foundryAccountName
    principalId: web.identity.principalId
  }
}

// ---------------- Salidas (las usa deploy.sh) ----------------
output webAppName string = web.name
output webAppUrl string = 'https://${web.properties.defaultHostName}'
output authCallbackUrl string = 'https://${web.properties.defaultHostName}/.auth/login/aad/callback'
output acrName string = acr.name
output acrLoginServer string = acr.properties.loginServer
output keyVaultName string = keyVault.name
output storageAccountName string = storage.name
output principalId string = web.identity.principalId
output appInsightsName string = appInsights.name
output postgresServerName string = usePostgres ? postgres.name : ''
output postgresHost string = usePostgres ? postgres.properties.fullyQualifiedDomainName : ''
output postgresDatabase string = usePostgres ? postgresDatabase : ''
