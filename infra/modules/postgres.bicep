// Azure Database for PostgreSQL flexible server:
//   - Microsoft Entra authentication only (password authentication disabled, no admin password)
//   - public network access disabled; reachable only through a private endpoint
//   - TLS required, minimum TLS 1.2
//   - database "insights"
// Role mapping for the managed identities is done afterwards by infra/scripts/bootstrap-db.sql.

@description('Azure region for the server.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Server name: 3-63 lowercase letters, digits and hyphens, globally unique.')
@minLength(3)
@maxLength(63)
param serverName string

@description('PostgreSQL major version.')
@allowed([
  '16'
  '17'
])
param postgresVersion string

@description('Compute SKU name, e.g. Standard_B1ms (Burstable) or Standard_D2ds_v5 (General Purpose).')
param skuName string

@description('Compute tier. Zone-redundant high availability is not available on Burstable.')
@allowed([
  'Burstable'
  'GeneralPurpose'
  'MemoryOptimized'
])
param skuTier string

@description('Provisioned storage in GiB.')
@minValue(32)
@maxValue(16384)
param storageSizeGB int

@description('Grow storage automatically when it nears full.')
param storageAutoGrow bool

@description('Days to keep automated backups (point-in-time restore window).')
@minValue(7)
@maxValue(35)
param backupRetentionDays int

@description('Store backups in the paired region as well. Must be chosen at creation time.')
param geoRedundantBackup bool

@description('Opt-in: zone-redundant high availability (a standby in another zone). Requires GeneralPurpose or MemoryOptimized and a region with availability zones; roughly doubles compute cost.')
param zoneRedundant bool

@description('Object id of the Microsoft Entra principal (preferably a group) that administers the server.')
param adminObjectId string

@description('Display name of that principal (group display name, user principal name, or service principal name).')
param adminPrincipalName string

@description('Type of that principal.')
@allowed([
  'Group'
  'User'
  'ServicePrincipal'
])
param adminPrincipalType string

@description('Name of the application database.')
param databaseName string

@description('Resource id of the subnet that hosts the private endpoint.')
param privateEndpointSubnetId string

@description('Resource id of the privatelink.postgres.database.azure.com private DNS zone.')
param privateDnsZoneId string

// Zone-redundant HA on Burstable is rejected by the service; fail at deployment start instead.
var haMode = zoneRedundant
  ? (skuTier == 'Burstable' ? fail('zoneRedundant requires skuTier GeneralPurpose or MemoryOptimized.') : 'ZoneRedundant')
  : 'Disabled'

resource server 'Microsoft.DBforPostgreSQL/flexibleServers@2026-10-01' = {
  name: serverName
  location: location
  tags: tags
  sku: {
    name: skuName
    tier: skuTier
  }
  properties: {
    createMode: 'Create'
    version: postgresVersion
    // No administratorLogin / administratorLoginPassword: with password authentication
    // disabled there is no password-based login on this server at all.
    authConfig: {
      activeDirectoryAuth: 'Enabled'
      passwordAuth: 'Disabled'
      tenantId: tenant().tenantId
    }
    storage: {
      storageSizeGB: storageSizeGB
      autoGrow: storageAutoGrow ? 'Enabled' : 'Disabled'
    }
    backup: {
      backupRetentionDays: backupRetentionDays
      geoRedundantBackup: geoRedundantBackup ? 'Enabled' : 'Disabled'
    }
    highAvailability: {
      mode: haMode
    }
    network: {
      // Private endpoint only. (Not VNet-injected: see infra/README.md for the trade-off.)
      publicNetworkAccess: 'Disabled'
    }
  }
}

// The Entra administrator must exist before anyone can connect to run bootstrap-db.sql.
resource admin 'Microsoft.DBforPostgreSQL/flexibleServers/administrators@2026-10-01' = {
  parent: server
  name: adminObjectId
  properties: {
    principalName: adminPrincipalName
    principalType: adminPrincipalType
    tenantId: tenant().tenantId
  }
}

resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2026-10-01' = {
  parent: server
  name: databaseName
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
  dependsOn: [
    admin
  ]
}

// Server parameters that make the TLS requirement explicit rather than relying on defaults.
var serverParameters = [
  {
    name: 'require_secure_connection'
    value: 'on'
  }
  {
    name: 'ssl_min_protocol_version'
    value: 'TLSv1.2'
  }
]

// The service accepts one configuration change at a time per server.
@batchSize(1)
resource configurations 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2026-10-01' = [
  for p in serverParameters: {
    parent: server
    name: p.name
    properties: {
      value: p.value
      source: 'user-override'
    }
    dependsOn: [
      database
    ]
  }
]

resource privateEndpoint 'Microsoft.Network/privateEndpoints@2026-03-01' = {
  name: 'pe-${serverName}'
  location: location
  tags: tags
  properties: {
    subnet: {
      id: privateEndpointSubnetId
    }
    privateLinkServiceConnections: [
      {
        name: 'postgresqlServer'
        properties: {
          privateLinkServiceId: server.id
          groupIds: [
            'postgresqlServer'
          ]
        }
      }
    ]
  }
}

resource privateDnsZoneGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2026-03-01' = {
  parent: privateEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [
      {
        name: 'privatelink-postgres-database-azure-com'
        properties: {
          privateDnsZoneId: privateDnsZoneId
        }
      }
    ]
  }
}

@description('Server FQDN. Resolves to the private endpoint address inside the virtual network.')
output fqdn string = server.properties.fullyQualifiedDomainName

@description('Server name.')
output name string = server.name

@description('Application database name.')
output databaseName string = database.name
