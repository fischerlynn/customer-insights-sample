// Customer insights sample on Azure Container Apps.
//
// Deployed once (2026-12-04, West US 2) as a hosted demo, with deployDemoIssuer and
// seedDemoData on. infra/README.md says what that verified, what it found, and what is still
// unverified; the default path with an external identity provider has not been deployed.
//
// Deploy in two phases (README "Deployment order"):
//   1. deployApps = false  -> network, logs, registry, identities, PostgreSQL, Key Vault, environment
//      then: run scripts/bootstrap-db.sql as the Entra admin, push images to the registry
//   2. deployApps = true   -> api, web and the migration job
//                             (plus the sign-in service and the seed job for a hosted demo)

targetScope = 'resourceGroup'

import { containerResources } from 'modules/types.bicep'

metadata description = 'Customer insights sample: Container Apps + PostgreSQL flexible server with managed identities.'

// ---------------------------------------------------------------------------------------
// General
// ---------------------------------------------------------------------------------------

@description('Short environment name used in resource names, e.g. "dev" or "demo". Lowercase letters and digits only.')
@minLength(2)
@maxLength(8)
param environmentName string

@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Extra tags merged into the standard tags on every resource.')
param extraTags object = {}

@description('Deploy the container apps and the migration job. Leave false for the first deployment, until images are pushed and the database roles are bootstrapped.')
param deployApps bool = false

// ---------------------------------------------------------------------------------------
// Images
// ---------------------------------------------------------------------------------------

@description('Repository name of the API image in the registry.')
param apiImageName string = 'insights-api'

@description('Tag of the API image. Prefer an immutable tag (version or commit sha) over "latest".')
@minLength(1)
@maxLength(128)
param apiImageTag string

@description('Repository name of the web image in the registry.')
param webImageName string = 'insights-web'

@description('Tag of the web image. Also its build identifier, which the web container accepts only as [A-Za-z0-9._-]{1,40}.')
@minLength(1)
@maxLength(40)
param webImageTag string

// ---------------------------------------------------------------------------------------
// Identity provider: a real OIDC provider, or (hosted demo only) the demonstration sign-in service
// ---------------------------------------------------------------------------------------

@description('OIDC issuer URL of the identity provider, e.g. https://login.microsoftonline.com/<tenant-id>/v2.0. Must be HTTPS. Required unless deployDemoIssuer is true, which sets it to the demonstration sign-in service.')
param oidcIssuer string = ''

@description('Audience the API requires in access tokens.')
@minLength(1)
param oidcAudience string = 'insights-api'

@description('Optional explicit JWKS URL. Empty: the API discovers it from the issuer\'s openid-configuration.')
param oidcJwksUrl string = ''

@description('Client id of the SPA registered with the identity provider (public client, authorization code + PKCE, redirect <web-url>/auth/callback). Required unless deployDemoIssuer is true.')
param oidcClientId string = ''

// ---------------------------------------------------------------------------------------
// Hosted demo (optional; off for anything that is not a demonstration)
// ---------------------------------------------------------------------------------------

@description('Deploy the demonstration sign-in service (issuer/ in password mode) and point the API and the SPA at it. For a hosted demo with synthetic data only: it is not a production identity provider.')
param deployDemoIssuer bool = false

@description('Repository name of the demonstration sign-in image in the registry.')
param issuerImageName string = 'insights-issuer'

@description('Tag of the demonstration sign-in image. Required when deployDemoIssuer and deployApps are true.')
@maxLength(128)
param issuerImageTag string = ''

@secure()
@description('Password hashes of the demo users: comma-separated username=scrypt:... pairs from `python -m dev_issuer.passwords`. Hashes only. Required when deployDemoIssuer and deployApps are true: the sign-in service is never deployed without passwords.')
param demoUserPasswordHashes string = ''

@description('Create the two demo tenants (in the migration job) and add a job that loads their synthetic data.')
param seedDemoData bool = false

// ---------------------------------------------------------------------------------------
// Database
// ---------------------------------------------------------------------------------------

@description('Object id of the Microsoft Entra group (recommended) or principal that administers PostgreSQL.')
@minLength(36)
@maxLength(36)
param postgresAdminObjectId string

@description('Display name of that group or principal (for a user: the user principal name).')
@minLength(1)
param postgresAdminName string

@description('Type of the administrator principal.')
@allowed([
  'Group'
  'User'
  'ServicePrincipal'
])
param postgresAdminPrincipalType string = 'Group'

@description('PostgreSQL major version (local development uses 17).')
@allowed([
  '16'
  '17'
])
param postgresVersion string = '17'

@description('PostgreSQL compute SKU.')
param postgresSkuName string = 'Standard_B1ms'

@description('PostgreSQL compute tier.')
@allowed([
  'Burstable'
  'GeneralPurpose'
  'MemoryOptimized'
])
param postgresSkuTier string = 'Burstable'

@description('PostgreSQL storage in GiB.')
@minValue(32)
@maxValue(16384)
param postgresStorageSizeGB int = 32

@description('Let PostgreSQL storage grow automatically.')
param postgresStorageAutoGrow bool = false

@description('Days of automated PostgreSQL backups (point-in-time restore window).')
@minValue(7)
@maxValue(35)
param postgresBackupRetentionDays int = 7

@description('Geo-redundant PostgreSQL backups (creation-time choice).')
param postgresGeoRedundantBackup bool = false

@description('Opt-in zone redundancy: zone-redundant HA for PostgreSQL (not on Burstable) and a zone-redundant Container Apps environment.')
param zoneRedundant bool = false

// ---------------------------------------------------------------------------------------
// Model providers (optional; the app runs fully offline without them)
// ---------------------------------------------------------------------------------------

@description('Narrative provider. "anthropic" takes effect only when anthropicApiKey is supplied.')
@allowed([
  'stub'
  'anthropic'
])
param narrativeProvider string = 'stub'

@secure()
@description('Optional Anthropic API key, stored in Key Vault. Leave empty to stay offline.')
param anthropicApiKey string = ''

@description('Optional Anthropic model id. Empty: application default.')
param anthropicModel string = ''

@description('Decision provider. "jev" takes effect only when jevApiKey is supplied.')
@allowed([
  'deterministic'
  'jev'
])
param decisionProvider string = 'deterministic'

@secure()
@description('Optional Jev API key, stored in Key Vault. Leave empty to stay offline.')
param jevApiKey string = ''

@description('Jev API base URL.')
param jevBaseUrl string = 'https://api.typesafe.ai'

@description('Jev model id.')
param jevModel string = 'jev-latest'

@description('Decision-model calls each workspace may make per UTC day (counted only when the decision provider is jev). 0 means unlimited.')
@minValue(0)
param decisionDailyCallLimit int = 200

@description('Show the guided tour panel in the web app. Meant for the hosted demo.')
param demoGuide bool = false

// ---------------------------------------------------------------------------------------
// Scale and size
// ---------------------------------------------------------------------------------------

@description('Minimum API replicas. 0 allows scale to zero (cold start on the first request).')
@minValue(0)
@maxValue(30)
param apiMinReplicas int = 1

@description('Maximum API replicas.')
@minValue(1)
@maxValue(30)
param apiMaxReplicas int = 3

@description('Concurrent requests per API replica before scaling out.')
@minValue(1)
@maxValue(1000)
param apiConcurrentRequests int = 50

@description('Minimum web replicas.')
@minValue(0)
@maxValue(30)
param webMinReplicas int = 1

@description('Maximum web replicas.')
@minValue(1)
@maxValue(30)
param webMaxReplicas int = 3

@description('CPU and memory per API replica (Consumption profile pairs: 0.25/0.5Gi, 0.5/1Gi, 1/2Gi, 2/4Gi).')
param apiResources containerResources = {
  cpu: '0.5'
  memory: '1Gi'
}

@description('CPU and memory per web replica.')
param webResources containerResources = {
  cpu: '0.25'
  memory: '0.5Gi'
}

// ---------------------------------------------------------------------------------------
// Network and logs
// ---------------------------------------------------------------------------------------

@description('Virtual network address space.')
param vnetAddressPrefix string = '10.40.0.0/16'

@description('Container Apps subnet (at least /27; cannot be resized later).')
param appsSubnetPrefix string = '10.40.0.0/23'

@description('Private endpoint subnet.')
param privateEndpointSubnetPrefix string = '10.40.2.0/27'

@description('Log Analytics retention in days.')
@minValue(30)
@maxValue(730)
param logRetentionDays int = 30

@description('Log Analytics daily ingestion cap in GB (-1 for none).')
@minValue(-1)
@maxValue(100)
param logDailyQuotaGb int = 1

// ---------------------------------------------------------------------------------------
// Naming
// ---------------------------------------------------------------------------------------

var workload = 'insights'
var suffix = take(uniqueString(subscription().id, resourceGroup().id, environmentName), 6)
var baseName = '${workload}-${environmentName}-${suffix}'

var names = {
  vnet: 'vnet-${baseName}'
  nsg: 'nsg-${baseName}'
  logs: 'log-${baseName}'
  registry: 'cr${workload}${environmentName}${suffix}'
  apiIdentity: 'id-${workload}-api-${environmentName}-${suffix}'
  migrationIdentity: 'id-${workload}-migrate-${environmentName}-${suffix}'
  webIdentity: 'id-${workload}-web-${environmentName}-${suffix}'
  postgres: 'psql-${baseName}'
  keyVault: 'kv-ins-${environmentName}-${suffix}'
  environment: 'cae-${baseName}'
  apiApp: 'ca-api-${environmentName}-${suffix}'
  webApp: 'ca-web-${environmentName}-${suffix}'
  migrationJob: 'caj-migrate-${environmentName}-${suffix}'
  issuerApp: 'ca-issuer-${environmentName}-${suffix}'
  seedJob: 'caj-seed-${environmentName}-${suffix}'
}

// Resource ids known before deployment; used to derive stable role assignment names.
var identityIds = {
  api: resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', names.apiIdentity)
  migration: resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', names.migrationIdentity)
  web: resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', names.webIdentity)
}

var tags = union(extraTags, {
  application: 'customer-insights-sample'
  environment: environmentName
  'managed-by': 'bicep'
})

var databaseName = 'insights'

// A provider that needs a key runs only when its key was supplied; otherwise the offline default.
var effectiveNarrativeProvider = empty(anthropicApiKey) ? 'stub' : narrativeProvider
var effectiveDecisionProvider = empty(jevApiKey) ? 'deterministic' : decisionProvider

// Identity provider the workloads use. Checked only in phase 2, so the foundation can be
// deployed before the provider's values are known.
var demoClientId = 'insights-web'
var deployIssuerApp = deployApps && deployDemoIssuer
var effectiveOidcIssuer = deployDemoIssuer
  ? demoIssuerUrl
  : (deployApps && !startsWith(oidcIssuer, 'https://')
      ? fail('oidcIssuer must be an https:// URL unless deployDemoIssuer is true.')
      : oidcIssuer)
var effectiveOidcClientId = deployDemoIssuer
  ? demoClientId
  : (deployApps && empty(oidcClientId)
      ? fail('oidcClientId is required unless deployDemoIssuer is true.')
      : oidcClientId)
// The demonstration sign-in service is never deployed without passwords or an explicit image.
var checkedDemoPasswordHashes = deployIssuerApp && empty(demoUserPasswordHashes)
  ? fail('demoUserPasswordHashes is required when deployDemoIssuer is true.')
  : demoUserPasswordHashes
var checkedIssuerImageTag = deployIssuerApp && empty(issuerImageTag)
  ? fail('issuerImageTag is required when deployDemoIssuer is true.')
  : issuerImageTag
// An external app's address is <app name>.<environment default domain>. Composing the two
// public URLs from names lets the sign-in service and the web app refer to each other
// without a deployment cycle.
var demoIssuerUrl = 'https://${names.issuerApp}.${containerEnv.outputs.defaultDomain}'
var webOrigin = 'https://${names.webApp}.${containerEnv.outputs.defaultDomain}'

// ---------------------------------------------------------------------------------------
// Foundation
// ---------------------------------------------------------------------------------------

module network 'modules/network.bicep' = {
  name: 'network'
  params: {
    location: location
    tags: tags
    vnetName: names.vnet
    nsgNamePrefix: names.nsg
    addressPrefix: vnetAddressPrefix
    appsSubnetPrefix: appsSubnetPrefix
    privateEndpointSubnetPrefix: privateEndpointSubnetPrefix
  }
}

module monitoring 'modules/monitoring.bicep' = {
  name: 'monitoring'
  params: {
    location: location
    tags: tags
    workspaceName: names.logs
    retentionInDays: logRetentionDays
    dailyQuotaGb: logDailyQuotaGb
  }
}

module identities 'modules/identities.bicep' = {
  name: 'identities'
  params: {
    location: location
    tags: tags
    apiIdentityName: names.apiIdentity
    migrationIdentityName: names.migrationIdentity
    webIdentityName: names.webIdentity
  }
}

module registry 'modules/registry.bicep' = {
  name: 'registry'
  params: {
    location: location
    tags: tags
    registryName: names.registry
    sku: 'Basic'
    pullIdentities: [
      {
        resourceId: identityIds.api
        principalId: identities.outputs.api.principalId
      }
      {
        resourceId: identityIds.migration
        principalId: identities.outputs.migration.principalId
      }
      {
        resourceId: identityIds.web
        principalId: identities.outputs.web.principalId
      }
    ]
  }
}

module postgres 'modules/postgres.bicep' = {
  name: 'postgres'
  params: {
    location: location
    tags: tags
    serverName: names.postgres
    postgresVersion: postgresVersion
    skuName: postgresSkuName
    skuTier: postgresSkuTier
    storageSizeGB: postgresStorageSizeGB
    storageAutoGrow: postgresStorageAutoGrow
    backupRetentionDays: postgresBackupRetentionDays
    geoRedundantBackup: postgresGeoRedundantBackup
    zoneRedundant: zoneRedundant
    adminObjectId: postgresAdminObjectId
    adminPrincipalName: postgresAdminName
    adminPrincipalType: postgresAdminPrincipalType
    databaseName: databaseName
    privateEndpointSubnetId: network.outputs.privateEndpointSubnetId
    privateDnsZoneId: network.outputs.postgresDnsZoneId
  }
}

module keyVault 'modules/keyvault.bicep' = {
  name: 'keyvault'
  params: {
    location: location
    tags: tags
    vaultName: names.keyVault
    softDeleteRetentionInDays: 90
    privateEndpointSubnetId: network.outputs.privateEndpointSubnetId
    privateDnsZoneId: network.outputs.keyVaultDnsZoneId
    apiIdentityResourceId: identityIds.api
    apiPrincipalId: identities.outputs.api.principalId
    anthropicApiKey: anthropicApiKey
    jevApiKey: jevApiKey
  }
}

module containerEnv 'modules/container-env.bicep' = {
  name: 'container-env'
  params: {
    location: location
    tags: tags
    environmentName: names.environment
    infrastructureSubnetId: network.outputs.appsSubnetId
    // The deterministic name (not the module output) keeps What-If predictions precise;
    // the explicit dependency keeps the ordering.
    logAnalyticsWorkspaceName: names.logs
    zoneRedundant: zoneRedundant
  }
  dependsOn: [
    monitoring
  ]
}

// ---------------------------------------------------------------------------------------
// Workloads (phase 2)
// ---------------------------------------------------------------------------------------

module api 'modules/api-app.bicep' = if (deployApps) {
  name: 'api-app'
  params: {
    location: location
    tags: tags
    appName: names.apiApp
    environmentId: containerEnv.outputs.id
    workloadProfileName: containerEnv.outputs.workloadProfileName
    image: '${registry.outputs.loginServer}/${apiImageName}:${apiImageTag}'
    registryServer: registry.outputs.loginServer
    identity: {
      id: identities.outputs.api.id
      clientId: identities.outputs.api.clientId
      name: identities.outputs.api.name
    }
    postgresFqdn: postgres.outputs.fqdn
    databaseName: postgres.outputs.databaseName
    oidc: {
      issuer: effectiveOidcIssuer
      audience: oidcAudience
      jwksUrl: oidcJwksUrl
    }
    providers: {
      narrativeProvider: effectiveNarrativeProvider
      anthropicModel: anthropicModel
      decisionProvider: effectiveDecisionProvider
      jevBaseUrl: jevBaseUrl
      jevModel: jevModel
    }
    // Using these outputs also orders the app after the per-secret role assignments.
    anthropicKeyUri: keyVault.outputs.anthropicKeyUri
    jevKeyUri: keyVault.outputs.jevKeyUri
    minReplicas: apiMinReplicas
    maxReplicas: apiMaxReplicas
    concurrentRequestsPerReplica: apiConcurrentRequests
    resources: apiResources
    decisionDailyCallLimit: decisionDailyCallLimit
    buildCommit: apiImageTag
  }
}

module web 'modules/web-app.bicep' = if (deployApps) {
  name: 'web-app'
  params: {
    location: location
    tags: tags
    appName: names.webApp
    environmentId: containerEnv.outputs.id
    workloadProfileName: containerEnv.outputs.workloadProfileName
    image: '${registry.outputs.loginServer}/${webImageName}:${webImageTag}'
    registryServer: registry.outputs.loginServer
    identity: {
      id: identities.outputs.web.id
      clientId: identities.outputs.web.clientId
      name: identities.outputs.web.name
    }
    apiUpstream: 'http://${api!.outputs.internalFqdn}'
    oidcAuthority: effectiveOidcIssuer
    oidcClientId: effectiveOidcClientId
    minReplicas: webMinReplicas
    maxReplicas: webMaxReplicas
    resources: webResources
    buildCommit: webImageTag
    demoGuide: demoGuide
  }
}

module migrationJob 'modules/migration-job.bicep' = if (deployApps) {
  name: 'migration-job'
  params: {
    location: location
    tags: tags
    jobName: names.migrationJob
    environmentId: containerEnv.outputs.id
    workloadProfileName: containerEnv.outputs.workloadProfileName
    image: '${registry.outputs.loginServer}/${apiImageName}:${apiImageTag}'
    registryServer: registry.outputs.loginServer
    identity: {
      id: identities.outputs.migration.id
      clientId: identities.outputs.migration.clientId
      name: identities.outputs.migration.name
    }
    postgresFqdn: postgres.outputs.fqdn
    databaseName: postgres.outputs.databaseName
    createDemoTenants: seedDemoData
    replicaTimeoutSeconds: 1800
    decisionDailyCallLimit: decisionDailyCallLimit
    buildCommit: apiImageTag
    resources: {
      cpu: '0.5'
      memory: '1Gi'
    }
  }
}

// Hosted demo only: the demonstration sign-in service. It pulls its image with the web
// identity, which can pull images and do nothing else.
module issuer 'modules/issuer-app.bicep' = if (deployIssuerApp) {
  name: 'issuer-app'
  params: {
    location: location
    tags: tags
    appName: names.issuerApp
    environmentId: containerEnv.outputs.id
    workloadProfileName: containerEnv.outputs.workloadProfileName
    image: '${registry.outputs.loginServer}/${issuerImageName}:${checkedIssuerImageTag}'
    registryServer: registry.outputs.loginServer
    identity: {
      id: identities.outputs.web.id
      clientId: identities.outputs.web.clientId
      name: identities.outputs.web.name
    }
    issuerUrl: demoIssuerUrl
    webOrigin: webOrigin
    tokenAudience: oidcAudience
    clientId: demoClientId
    passwordHashes: checkedDemoPasswordHashes
    resources: {
      cpu: '0.25'
      memory: '0.5Gi'
    }
  }
}

// Hosted demo only: loads the synthetic demo data as the API identity, with the API's providers.
module seedJob 'modules/seed-job.bicep' = if (deployApps && seedDemoData) {
  name: 'seed-job'
  params: {
    location: location
    tags: tags
    jobName: names.seedJob
    environmentId: containerEnv.outputs.id
    workloadProfileName: containerEnv.outputs.workloadProfileName
    image: '${registry.outputs.loginServer}/${apiImageName}:${apiImageTag}'
    registryServer: registry.outputs.loginServer
    identity: {
      id: identities.outputs.api.id
      clientId: identities.outputs.api.clientId
      name: identities.outputs.api.name
    }
    postgresFqdn: postgres.outputs.fqdn
    databaseName: postgres.outputs.databaseName
    providers: {
      narrativeProvider: effectiveNarrativeProvider
      anthropicModel: anthropicModel
      decisionProvider: effectiveDecisionProvider
      jevBaseUrl: jevBaseUrl
      jevModel: jevModel
    }
    anthropicKeyUri: keyVault.outputs.anthropicKeyUri
    jevKeyUri: keyVault.outputs.jevKeyUri
    replicaTimeoutSeconds: 1800
    decisionDailyCallLimit: decisionDailyCallLimit
    buildCommit: apiImageTag
    resources: {
      cpu: '1'
      memory: '2Gi'
    }
  }
}

// ---------------------------------------------------------------------------------------
// Outputs (no secrets)
// ---------------------------------------------------------------------------------------

@description('Public URL of the web app (empty until deployApps = true). Register <url>/auth/callback as the SPA redirect URI.')
output webUrl string = deployApps ? web!.outputs.url : ''

@description('Internal FQDN of the API inside the Container Apps environment (empty until deployApps = true).')
output apiInternalFqdn string = deployApps ? api!.outputs.internalFqdn : ''

@description('Container registry login server.')
output registryLoginServer string = registry.outputs.loginServer

@description('Name of the migration job (empty until deployApps = true).')
output migrationJobName string = deployApps ? migrationJob!.outputs.name : ''

@description('Public URL of the demonstration sign-in service (empty unless deployDemoIssuer and deployApps are true).')
output demoIssuerUrl string = deployIssuerApp ? issuer!.outputs.url : ''

@description('Name of the demo data job (empty unless seedDemoData and deployApps are true). Start it after the migration job.')
output seedJobName string = deployApps && seedDemoData ? seedJob!.outputs.name : ''

@description('API identity name: also its PostgreSQL role name (bootstrap-db.sql variable api_identity).')
output apiIdentityName string = identities.outputs.api.name

@description('API identity client id.')
output apiIdentityClientId string = identities.outputs.api.clientId

@description('API identity principal (object) id (bootstrap-db.sql variable api_object_id).')
output apiIdentityPrincipalId string = identities.outputs.api.principalId

@description('Migration identity name: also its PostgreSQL role name (bootstrap-db.sql variable migration_identity).')
output migrationIdentityName string = identities.outputs.migration.name

@description('Migration identity client id.')
output migrationIdentityClientId string = identities.outputs.migration.clientId

@description('Migration identity principal (object) id (bootstrap-db.sql variable migration_object_id).')
output migrationIdentityPrincipalId string = identities.outputs.migration.principalId

@description('Web identity name (image pull only).')
output webIdentityName string = identities.outputs.web.name

@description('Web identity client id.')
output webIdentityClientId string = identities.outputs.web.clientId

@description('PostgreSQL server FQDN (resolves privately inside the virtual network).')
output postgresFqdn string = postgres.outputs.fqdn

@description('Key Vault name.')
output keyVaultName string = keyVault.outputs.name
