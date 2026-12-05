// Manually triggered Container Apps job that applies database migrations.
// Uses the API image but runs as the migration identity, whose PostgreSQL role owns the
// schema. The request-serving API identity never holds schema-change rights.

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

@description('Full image reference of the API image (it contains alembic and the migrations).')
param image string

@description('Registry login server the image is pulled from.')
param registryServer string

@description('Migration identity: id, clientId and name (the name is also its PostgreSQL role).')
param identity identityInfo

@description('PostgreSQL server FQDN.')
param postgresFqdn string

@description('Application database name.')
param databaseName string

@description('Hosted demo only: after migrating, also create the two demo tenants. Tenants are written with the schema owner\'s identity, which only this job holds.')
param createDemoTenants bool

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

var migrationDatabaseUrl = 'postgresql+asyncpg://${identity.name}@${postgresFqdn}:5432/${databaseName}?ssl=require'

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
      // A failed migration needs a person to look at it, not an automatic retry.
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
          name: 'migrate'
          image: image
          command: createDemoTenants ? ['/bin/sh', '-c'] : ['alembic']
          args: createDemoTenants
            ? ['alembic upgrade head && python -m insights_api.seed --step tenants']
            : ['upgrade', 'head']
          resources: {
            cpu: json(resources.cpu)
            memory: resources.memory
          }
          env: [
            { name: 'DB_AUTH_MODE', value: 'azure_identity' }
            { name: 'AZURE_CLIENT_ID', value: identity.clientId }
            { name: 'MIGRATION_DATABASE_URL', value: migrationDatabaseUrl }
            { name: 'LOG_FORMAT', value: 'json' }
            { name: 'DECISION_DAILY_CALL_LIMIT', value: string(decisionDailyCallLimit) }
            { name: 'BUILD_COMMIT', value: buildCommit }
          ]
        }
      ]
    }
  }
}

@description('Job name (start it with `az containerapp job start`).')
output name string = job.name
