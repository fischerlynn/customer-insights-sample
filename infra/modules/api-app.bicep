// The API container app.
//   - ingress is INTERNAL: reachable only from inside the Container Apps environment
//   - connects to PostgreSQL as its own managed identity (no password; the app fetches a
//     Microsoft Entra token), as a role that cannot change the schema or bypass RLS
//   - provider keys, when present, are Key Vault references resolved with the same identity

import { identityInfo, oidcSettings, providerSettings, containerResources } from 'types.bicep'

@description('Azure region for the app.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Container app name; also the host name other apps in the environment use to reach it.')
@maxLength(32)
param appName string

@description('Container Apps environment resource id.')
param environmentId string

@description('Workload profile the app runs on.')
param workloadProfileName string

@description('Full image reference, e.g. <registry>.azurecr.io/insights-api:1.0.0.')
param image string

@description('Registry login server the image is pulled from.')
param registryServer string

@description('API identity: id, clientId and name (the name is also its PostgreSQL role).')
param identity identityInfo

@description('PostgreSQL server FQDN.')
param postgresFqdn string

@description('Application database name.')
param databaseName string

@description('OIDC settings of the identity provider whose tokens the API accepts.')
param oidc oidcSettings

@description('Model-provider settings. Providers are already forced to their offline defaults when no key exists.')
param providers providerSettings

@description('Key Vault URI of the Anthropic key, or empty.')
param anthropicKeyUri string

@description('Key Vault URI of the Jev key, or empty.')
param jevKeyUri string

@description('Minimum number of replicas. 0 lets the API scale to zero when idle (cold starts on first request).')
@minValue(0)
@maxValue(30)
param minReplicas int

@description('Maximum number of replicas.')
@minValue(1)
@maxValue(30)
param maxReplicas int

@description('Concurrent HTTP requests per replica before another replica is added.')
@minValue(1)
@maxValue(1000)
param concurrentRequestsPerReplica int

@description('Decision-model calls each workspace may make per UTC day. 0 means unlimited.')
@minValue(0)
param decisionDailyCallLimit int

@description('Build identifier reported by /healthz and /me: the API image tag.')
param buildCommit string

@description('CPU and memory of one replica.')
param resources containerResources

// Passwordless connection string: the user is the identity's PostgreSQL role, and the
// application supplies a Microsoft Entra access token as the password at connect time.
var databaseUrl = 'postgresql+asyncpg://${identity.name}@${postgresFqdn}:5432/${databaseName}?ssl=require'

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
  { name: 'OIDC_ISSUER', value: oidc.issuer }
  { name: 'OIDC_AUDIENCE', value: oidc.audience }
  { name: 'NARRATIVE_PROVIDER', value: providers.narrativeProvider }
  { name: 'DECISION_PROVIDER', value: providers.decisionProvider }
  { name: 'JEV_BASE_URL', value: providers.jevBaseUrl }
  { name: 'JEV_MODEL', value: providers.jevModel }
  { name: 'LOG_FORMAT', value: 'json' }
  { name: 'LOG_LEVEL', value: 'INFO' }
  { name: 'DECISION_DAILY_CALL_LIMIT', value: string(decisionDailyCallLimit) }
  { name: 'BUILD_COMMIT', value: buildCommit }
]

var optionalEnv = concat(
  empty(oidc.jwksUrl) ? [] : [{ name: 'OIDC_JWKS_URL', value: oidc.jwksUrl }],
  empty(providers.anthropicModel) ? [] : [{ name: 'ANTHROPIC_MODEL', value: providers.anthropicModel }],
  empty(anthropicKeyUri) ? [] : [{ name: 'ANTHROPIC_API_KEY', secretRef: 'anthropic-api-key' }],
  empty(jevKeyUri) ? [] : [{ name: 'JEV_API_KEY', secretRef: 'jev-api-key' }]
)

resource api 'Microsoft.App/containerApps@2026-07-01' = {
  name: appName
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
      activeRevisionsMode: 'Single'
      ingress: {
        external: false
        targetPort: 8000
        transport: 'http'
        // Plain HTTP is accepted only inside the environment (the web app's reverse proxy);
        // the environment encrypts app-to-app traffic (peerTrafficConfiguration).
        allowInsecure: true
      }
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
          name: 'api'
          image: image
          resources: {
            cpu: json(resources.cpu)
            memory: resources.memory
          }
          env: concat(baseEnv, optionalEnv)
          probes: [
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: 8000
              }
              initialDelaySeconds: 5
              periodSeconds: 15
              failureThreshold: 3
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/readyz'
                port: 8000
              }
              initialDelaySeconds: 5
              periodSeconds: 10
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
        rules: [
          {
            name: 'http-concurrency'
            http: {
              metadata: {
                concurrentRequests: string(concurrentRequestsPerReplica)
              }
            }
          }
        ]
      }
    }
  }
}

@description('Internal FQDN of the API (<app>.internal.<environment domain>).')
output internalFqdn string = api.properties.configuration.ingress.fqdn

@description('App name.')
output name string = api.name
