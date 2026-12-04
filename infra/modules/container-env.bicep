// Container Apps environment: workload profiles, integrated into the virtual network,
// logs sent to Log Analytics, traffic between apps encrypted by the platform.

@description('Azure region for the environment.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Environment name.')
param environmentName string

@description('Resource id of the subnet delegated to Microsoft.App/environments.')
param infrastructureSubnetId string

@description('Name of the Log Analytics workspace (same resource group) that receives logs.')
param logAnalyticsWorkspaceName string

@description('Spread the environment across availability zones. Requires a region with zones.')
param zoneRedundant bool

resource workspace 'Microsoft.OperationalInsights/workspaces@2025-02-01' existing = {
  name: logAnalyticsWorkspaceName
}

resource environment 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: environmentName
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: workspace.properties.customerId
        // Read here, never passed between modules or emitted as an output.
        sharedKey: workspace.listKeys().primarySharedKey
      }
    }
    vnetConfiguration: {
      infrastructureSubnetId: infrastructureSubnetId
      // false = the environment has a public entry point, used only by apps whose ingress is
      // external (the web app). The API's ingress is internal and unreachable from outside.
      internal: false
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
    peerTrafficConfiguration: {
      encryption: {
        enabled: true
      }
    }
    zoneRedundant: zoneRedundant
  }
}

@description('Environment resource id.')
output id string = environment.id

@description('Default domain of the environment (apps get <app>.<domain>, internal apps <app>.internal.<domain>).')
output defaultDomain string = environment.properties.defaultDomain

@description('Name of the workload profile apps run on.')
output workloadProfileName string = 'Consumption'
