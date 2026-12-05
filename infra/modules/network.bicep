// Virtual network with two subnets:
//   snet-apps     delegated to Microsoft.App/environments (Container Apps, workload profiles)
//   snet-private  private endpoints for PostgreSQL and Key Vault
// plus the private DNS zones those endpoints register in, linked to the network.

@description('Azure region for the network resources.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Virtual network name.')
param vnetName string

@description('Network security group name prefix; "-apps" and "-private" are appended.')
param nsgNamePrefix string

@description('Address space of the virtual network.')
param addressPrefix string

@description('Prefix of the Container Apps subnet. Workload-profile environments need at least /27; /23 leaves room to scale.')
param appsSubnetPrefix string

@description('Prefix of the private endpoint subnet.')
param privateEndpointSubnetPrefix string

// Documented zone name for PostgreSQL flexible server private endpoints in Azure public cloud.
// environment() publishes no PostgreSQL suffix; sovereign clouds use a different zone.
var postgresDnsZoneName = 'privatelink.postgres.database.azure.com'
// Key Vault's private-link zone is "privatelink.vaultcore.<cloud suffix>", not the vault's own
// ".vault.<cloud suffix>" name: a vault's public name is a CNAME to
// "<name>.privatelink.vaultcore.azure.net". environment() publishes the vault suffix
// (".vault.azure.net"), so the zone name is derived from it. With the wrong zone name the
// private endpoint's DNS zone group writes no record, the vault name keeps resolving to its
// public address, and Key Vault references fail (found on the first real deployment).
var keyVaultDnsZoneName = replace('privatelink${environment().suffixes.keyvaultDns}', '.vault.', '.vaultcore.')

resource appsNsg 'Microsoft.Network/networkSecurityGroups@2026-03-01' = {
  name: '${nsgNamePrefix}-apps'
  location: location
  tags: tags
  properties: {
    // The platform defaults (allow VNet and load balancer inbound, deny other inbound) are
    // what an external workload-profile environment needs: public ingress for the web app
    // arrives through the environment's public IP, not through this subnet.
    securityRules: []
  }
}

resource privateNsg 'Microsoft.Network/networkSecurityGroups@2026-03-01' = {
  name: '${nsgNamePrefix}-private'
  location: location
  tags: tags
  properties: {
    securityRules: [
      {
        name: 'allow-apps-to-postgres'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: appsSubnetPrefix
          sourcePortRange: '*'
          destinationAddressPrefix: privateEndpointSubnetPrefix
          destinationPortRange: '5432'
        }
      }
      {
        name: 'allow-apps-to-keyvault'
        properties: {
          priority: 110
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: appsSubnetPrefix
          sourcePortRange: '*'
          destinationAddressPrefix: privateEndpointSubnetPrefix
          destinationPortRange: '443'
        }
      }
      {
        name: 'deny-other-vnet-inbound'
        properties: {
          priority: 4000
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2026-03-01' = {
  name: vnetName
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: [
        addressPrefix
      ]
    }
    subnets: [
      {
        name: 'snet-apps'
        properties: {
          addressPrefix: appsSubnetPrefix
          networkSecurityGroup: {
            id: appsNsg.id
          }
          delegations: [
            {
              name: 'container-apps'
              properties: {
                serviceName: 'Microsoft.App/environments'
              }
            }
          ]
        }
      }
      {
        name: 'snet-private'
        properties: {
          addressPrefix: privateEndpointSubnetPrefix
          networkSecurityGroup: {
            id: privateNsg.id
          }
          // Make the NSG above apply to the private endpoints in this subnet.
          privateEndpointNetworkPolicies: 'NetworkSecurityGroupEnabled'
        }
      }
    ]
  }

  resource appsSubnet 'subnets' existing = {
    name: 'snet-apps'
  }

  resource privateSubnet 'subnets' existing = {
    name: 'snet-private'
  }
}

resource postgresDnsZone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: postgresDnsZoneName
  location: 'global'
  tags: tags
}

resource postgresDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: postgresDnsZone
  name: '${vnetName}-link'
  location: 'global'
  tags: tags
  properties: {
    registrationEnabled: false
    virtualNetwork: {
      id: vnet.id
    }
  }
}

resource keyVaultDnsZone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: keyVaultDnsZoneName
  location: 'global'
  tags: tags
}

resource keyVaultDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: keyVaultDnsZone
  name: '${vnetName}-link'
  location: 'global'
  tags: tags
  properties: {
    registrationEnabled: false
    virtualNetwork: {
      id: vnet.id
    }
  }
}

@description('Resource id of the Container Apps (infrastructure) subnet.')
output appsSubnetId string = vnet::appsSubnet.id

@description('Resource id of the private endpoint subnet.')
output privateEndpointSubnetId string = vnet::privateSubnet.id

@description('Resource id of the PostgreSQL private DNS zone.')
output postgresDnsZoneId string = postgresDnsZone.id

@description('Resource id of the Key Vault private DNS zone.')
output keyVaultDnsZoneId string = keyVaultDnsZone.id
