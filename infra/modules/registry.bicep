// Azure Container Registry with the admin user and anonymous pull disabled.
// Images are pulled by the workloads' managed identities, each granted AcrPull on this
// registry only (not on the resource group).

@description('Azure region for the registry.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Registry name: 5-50 alphanumeric characters, globally unique.')
@minLength(5)
@maxLength(50)
param registryName string

@description('Registry SKU. Basic is enough for a sample; Premium is needed for private endpoints and geo-replication.')
@allowed([
  'Basic'
  'Standard'
  'Premium'
])
param sku string

@description('Managed identities that may pull images: resource id (for a stable assignment name) and principal (object) id.')
param pullIdentities pullIdentity[]

type pullIdentity = {
  resourceId: string
  principalId: string
}

// Built-in role "AcrPull" (a fixed, tenant-independent role definition id).
var acrPullRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')

resource registry 'Microsoft.ContainerRegistry/registries@2025-04-01' = {
  name: registryName
  location: location
  tags: tags
  sku: {
    name: sku
  }
  properties: {
    adminUserEnabled: false
    anonymousPullEnabled: false
    // Basic and Standard registries are reachable over the public endpoint, but only with a
    // Microsoft Entra token: there is no admin password and no anonymous pull.
    publicNetworkAccess: 'Enabled'
  }
}

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for puller in pullIdentities: {
    name: guid(registry.id, puller.resourceId, acrPullRoleId)
    scope: registry
    properties: {
      roleDefinitionId: acrPullRoleId
      principalId: puller.principalId
      principalType: 'ServicePrincipal'
    }
  }
]

@description('Registry login server, e.g. <name>.azurecr.io.')
output loginServer string = registry.properties.loginServer

@description('Registry name.')
output name string = registry.name
