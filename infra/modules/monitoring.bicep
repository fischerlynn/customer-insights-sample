// Log Analytics workspace that receives Container Apps console and system logs.

@description('Azure region for the workspace.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Workspace name.')
param workspaceName string

@description('Days to retain log data.')
@minValue(30)
@maxValue(730)
param retentionInDays int

@description('Daily ingestion cap in GB; -1 means no cap. A cap protects a demo deployment from a runaway log bill.')
@minValue(-1)
@maxValue(100)
param dailyQuotaGb int

resource workspace 'Microsoft.OperationalInsights/workspaces@2025-02-01' = {
  name: workspaceName
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: retentionInDays
    workspaceCapping: {
      dailyQuotaGb: dailyQuotaGb
    }
    features: {
      // Query access follows Azure RBAC on the workspace or the resource that sent the data.
      enableLogAccessUsingOnlyResourcePermissions: true
    }
  }
}

@description('Workspace name (the environment module reads its key itself; no secret leaves this module).')
output workspaceName string = workspace.name
