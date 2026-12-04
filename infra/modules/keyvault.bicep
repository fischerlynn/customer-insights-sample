// Key Vault for the optional model-provider API keys.
//   - Azure RBAC authorization (no access policies), soft delete + purge protection
//   - public network access disabled; Container Apps reach it through a private endpoint
//   - a secret is created only when its key is supplied; otherwise the app stays offline
//   - the API identity gets "Key Vault Secrets User" on each individual secret, not the vault

@description('Azure region for the vault.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Vault name: 3-24 letters, digits and hyphens, globally unique.')
@minLength(3)
@maxLength(24)
param vaultName string

@description('Days a deleted vault or secret stays recoverable.')
@minValue(7)
@maxValue(90)
param softDeleteRetentionInDays int

@description('Resource id of the subnet that hosts the private endpoint.')
param privateEndpointSubnetId string

@description('Resource id of the Key Vault private DNS zone.')
param privateDnsZoneId string

@description('Resource id of the API identity (known before deployment; gives stable role assignment names).')
param apiIdentityResourceId string

@description('Principal (object) id of the API identity, granted read access to each secret.')
param apiPrincipalId string

@secure()
@description('Optional Anthropic API key. Empty: no secret is created.')
param anthropicApiKey string

@secure()
@description('Optional Jev API key. Empty: no secret is created.')
param jevApiKey string

// Built-in role "Key Vault Secrets User" (a fixed, tenant-independent role definition id).
var secretsUserRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')

var createAnthropicSecret = !empty(anthropicApiKey)
var createJevSecret = !empty(jevApiKey)

resource vault 'Microsoft.KeyVault/vaults@2026-05-15' = {
  name: vaultName
  location: location
  tags: tags
  properties: {
    tenantId: tenant().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: softDeleteRetentionInDays
    enablePurgeProtection: true
    enabledForDeployment: false
    enabledForDiskEncryption: false
    enabledForTemplateDeployment: false
    publicNetworkAccess: 'Disabled'
    networkAcls: {
      defaultAction: 'Deny'
      bypass: 'None'
    }
  }
}

// Secrets are written through Azure Resource Manager (control plane), which is unaffected by
// the vault firewall, so the deployment does not need data-plane network access.
resource anthropicSecret 'Microsoft.KeyVault/vaults/secrets@2026-05-15' = if (createAnthropicSecret) {
  parent: vault
  name: 'anthropic-api-key'
  properties: {
    value: anthropicApiKey
    contentType: 'text/plain'
  }
}

resource jevSecret 'Microsoft.KeyVault/vaults/secrets@2026-05-15' = if (createJevSecret) {
  parent: vault
  name: 'jev-api-key'
  properties: {
    value: jevApiKey
    contentType: 'text/plain'
  }
}

resource anthropicSecretReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (createAnthropicSecret) {
  name: guid(vault.id, 'anthropic-api-key', apiIdentityResourceId, secretsUserRoleId)
  scope: anthropicSecret
  properties: {
    roleDefinitionId: secretsUserRoleId
    principalId: apiPrincipalId
    principalType: 'ServicePrincipal'
  }
}

resource jevSecretReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (createJevSecret) {
  name: guid(vault.id, 'jev-api-key', apiIdentityResourceId, secretsUserRoleId)
  scope: jevSecret
  properties: {
    roleDefinitionId: secretsUserRoleId
    principalId: apiPrincipalId
    principalType: 'ServicePrincipal'
  }
}

resource privateEndpoint 'Microsoft.Network/privateEndpoints@2026-03-01' = {
  name: 'pe-${vaultName}'
  location: location
  tags: tags
  properties: {
    subnet: {
      id: privateEndpointSubnetId
    }
    privateLinkServiceConnections: [
      {
        name: 'vault'
        properties: {
          privateLinkServiceId: vault.id
          groupIds: [
            'vault'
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
        name: 'privatelink-vaultcore-azure-net'
        properties: {
          privateDnsZoneId: privateDnsZoneId
        }
      }
    ]
  }
}

@description('Vault name.')
output name string = vault.name

@description('Versionless URI of the Anthropic key in the vault, or empty when no key was supplied. A location, not the value.')
output anthropicKeyUri string = createAnthropicSecret ? anthropicSecret!.properties.secretUri : ''

@description('Versionless URI of the Jev key in the vault, or empty when no key was supplied. A location, not the value.')
output jevKeyUri string = createJevSecret ? jevSecret!.properties.secretUri : ''
