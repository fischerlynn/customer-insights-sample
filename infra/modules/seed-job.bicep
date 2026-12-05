// Manually triggered Container Apps job that loads the synthetic demo data.
//
// Runs `python -m insights_api.seed --step data` from the API image as the API identity,
// so the data goes through the same row-level security, privacy gate and audit trail as a
// request would. The demo tenants themselves are created by the migration job (which holds
// the schema owner's identity) when createDemoTenants is on. Idempotent: safe to start again.
//
// It uses the same model providers as the API, with the same Key Vault references resolved
// by the same identity, so the seeded profiles are produced exactly as a profile built
// through the API would be. With no keys supplied that means the offline providers.

import { identityInfo, containerResources, providerSettings } from 'types.bicep'

@description('Azure region for the job.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Job name.')
@maxLength(32)
param jobName string

@description('Container Apps environment resource id.')
param environmentId string

@description('Workload profile the job runs on.')
param workloadProfileName string

@description('Full image reference of the API image.')
param image string

@description('Registry login server the image is pulled from.')
param registryServer string

@description('API identity: id, clientId and name (the name is also its PostgreSQL role).')
param identity identityInfo

@description('PostgreSQL server FQDN.')
param postgresFqdn string

@description('Application database name.')
param databaseName string

@description('Model-provider settings, the same as the API\'s. Providers are already forced to their offline defaults when no key exists.')
param providers providerSettings

@description('Key Vault URI of the Anthropic key, or empty.')
param anthropicKeyUri string

@description('Key Vault URI of the Jev key, or empty.')
param jevKeyUri string

@description('Seconds one execution may run before it is stopped.')
@minValue(60)
@maxValue(7200)
param replicaTimeoutSeconds int

@description('Decision-model calls each workspace may make per UTC day. 0 means unlimited.')
@minValue(0)
param decisionDailyCallLimit int

@description('Build identifier reported by /healthz and /me: the API image tag.')
param buildCommit string

@description('CPU and memory of the job replica.')
param resources containerResources

var databaseUrl = 'postgresql+asyncpg://${identity.name}@${postgresFqdn}:5432/${databaseName}?ssl=require'

// Key Vault references, resolved by the API identity (Key Vault Secrets User on each secret).
var secrets = concat(
  empty(anthropicKeyUri)
    ? []
    : [
        {
          name: 'anthropic-api-key'
          keyVaultUrl: anthropicKeyUri
          identity: identity.id
        }
      ],
  empty(jevKeyUri)
    ? []
    : [
        {
          name: 'jev-api-key'
          keyVaultUrl: jevKeyUri
          identity: identity.id
        }
      ]
)

var baseEnv = [
  { name: 'DB_AUTH_MODE', value: 'azure_identity' }
  { name: 'AZURE_CLIENT_ID', value: identity.clientId }
  { name: 'DATABASE_URL', value: databaseUrl }
  { name: 'NARRATIVE_PROVIDER', value: providers.narrativeProvider }
  { name: 'DECISION_PROVIDER', value: providers.decisionProvider }
  { name: 'JEV_BASE_URL', value: providers.jevBaseUrl }
  { name: 'JEV_MODEL', value: providers.jevModel }
  { name: 'LOG_FORMAT', value: 'json' }
  { name: 'DECISION_DAILY_CALL_LIMIT', value: string(decisionDailyCallLimit) }
  { name: 'BUILD_COMMIT', value: buildCommit }
]

var containerEnv = concat(
  baseEnv,
  empty(providers.anthropicModel) ? [] : [{ name: 'ANTHROPIC_MODEL', value: providers.anthropicModel }],
  empty(anthropicKeyUri) ? [] : [{ name: 'ANTHROPIC_API_KEY', secretRef: 'anthropic-api-key' }],
  empty(jevKeyUri) ? [] : [{ name: 'JEV_API_KEY', secretRef: 'jev-api-key' }]
)

resource job 'Microsoft.App/jobs@2026-07-01' = {
  name: jobName
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    environmentId: environmentId
    workloadProfileName: workloadProfileName
    configuration: {
      triggerType: 'Manual'
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      replicaTimeout: replicaTimeoutSeconds
      replicaRetryLimit: 0
      registries: [
        {
          server: registryServer
          identity: identity.id
        }
      ]
      secrets: secrets
    }
    template: {
      containers: [
        {
          name: 'seed'
          image: image
          command: [
            'python'
          ]
          args: [
            '-m'
            'insights_api.seed'
            '--step'
            'data'
          ]
          resources: {
            cpu: json(resources.cpu)
            memory: resources.memory
          }
          env: containerEnv
        }
      ]
    }
  }
}

@description('Job name (start it with `az containerapp job start`).')
output name string = job.name
