// Manually triggered Container Apps job that loads the synthetic demo data.
//
// Runs `python -m insights_api.seed --step data` from the API image as the API identity,
// so the data goes through the same row-level security, privacy gate and audit trail as a
// request would. The demo tenants themselves are created by the migration job (which holds
// the schema owner's identity) when createDemoTenants is on. Idempotent: safe to start again.
//
// The offline providers are used whatever the API is configured with, so loading demo data
// never calls a hosted model.

import { identityInfo, containerResources } from 'types.bicep'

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

@description('Seconds one execution may run before it is stopped.')
@minValue(60)
@maxValue(7200)
param replicaTimeoutSeconds int

@description('CPU and memory of the job replica.')
param resources containerResources

var databaseUrl = 'postgresql+asyncpg://${identity.name}@${postgresFqdn}:5432/${databaseName}?ssl=require'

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
          env: [
            { name: 'DB_AUTH_MODE', value: 'azure_identity' }
            { name: 'AZURE_CLIENT_ID', value: identity.clientId }
            { name: 'DATABASE_URL', value: databaseUrl }
            { name: 'NARRATIVE_PROVIDER', value: 'stub' }
            { name: 'DECISION_PROVIDER', value: 'deterministic' }
            { name: 'LOG_FORMAT', value: 'json' }
          ]
        }
      ]
    }
  }
}

@description('Job name (start it with `az containerapp job start`).')
output name string = job.name
