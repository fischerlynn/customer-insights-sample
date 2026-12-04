// User-assigned managed identities. Each workload gets its own so that rights stay separate:
//   api      serves requests; maps to a PostgreSQL role that is a member of insights_app
//            (no schema rights, cannot bypass row-level security); reads the provider keys.
//   migrate  runs `alembic upgrade head`; maps to the PostgreSQL role that owns the schema.
//   web      only pulls its image; it has no database or Key Vault access at all.

@description('Azure region for the identities.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Name of the API identity. Also becomes the PostgreSQL role name of the API.')
param apiIdentityName string

@description('Name of the migration identity. Also becomes the PostgreSQL role name that owns the schema.')
param migrationIdentityName string

@description('Name of the web identity (image pull only).')
param webIdentityName string

resource apiIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: apiIdentityName
  location: location
  tags: tags
}

resource migrationIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: migrationIdentityName
  location: location
  tags: tags
}

resource webIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: webIdentityName
  location: location
  tags: tags
}

@description('API identity: resource id, client id, principal (object) id and name.')
output api object = {
  id: apiIdentity.id
  clientId: apiIdentity.properties.clientId
  principalId: apiIdentity.properties.principalId
  name: apiIdentity.name
}

@description('Migration identity: resource id, client id, principal (object) id and name.')
output migration object = {
  id: migrationIdentity.id
  clientId: migrationIdentity.properties.clientId
  principalId: migrationIdentity.properties.principalId
  name: migrationIdentity.name
}

@description('Web identity: resource id, client id, principal (object) id and name.')
output web object = {
  id: webIdentity.id
  clientId: webIdentity.properties.clientId
  principalId: webIdentity.properties.principalId
  name: webIdentity.name
}
