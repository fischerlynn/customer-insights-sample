// Example parameters. EVERY value here is a placeholder: the GUIDs are deliberately fake
// (all zeros / repeated digits) and the issuer is a documentation domain. Replace them with
// your own values in a copy that you do not commit.
using 'main.bicep'

param environmentName = 'demo'

// Phase 1 (foundation) first; set to true for phase 2 once images are pushed and
// scripts/bootstrap-db.sql has been run.
param deployApps = false

param apiImageTag = '0.1.0'
param webImageTag = '0.1.0'

// A real OIDC provider. Example shape for Microsoft Entra ID:
//   https://login.microsoftonline.com/<tenant-id>/v2.0
param oidcIssuer = 'https://login.example.com/00000000-0000-0000-0000-000000000000/v2.0'
param oidcAudience = 'api://00000000-0000-0000-0000-000000000001'
param oidcJwksUrl = ''
param oidcClientId = '00000000-0000-0000-0000-000000000002'

// Microsoft Entra group that administers PostgreSQL.
param postgresAdminObjectId = '11111111-2222-3333-4444-555555555555'
param postgresAdminName = 'example-insights-db-admins'
param postgresAdminPrincipalType = 'Group'

// Offline defaults. To enable a hosted provider, pass its key at deployment time, e.g.
//   az deployment group create ... --parameters anthropicApiKey=<value from your secret store>
// and never write a key into this file.
param narrativeProvider = 'stub'
param decisionProvider = 'deterministic'

// The guided tour panel in the web app, for the hosted demo.
param demoGuide = true
