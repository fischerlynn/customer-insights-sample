// Shared user-defined types, imported by main.bicep and the app modules.

@export()
@description('A user-assigned managed identity as the app modules need it.')
type identityInfo = {
  @description('Resource id.')
  id: string
  @description('Client (application) id; used as AZURE_CLIENT_ID.')
  clientId: string
  @description('Resource name; also the PostgreSQL role name mapped to this identity.')
  name: string
}

@export()
@description('Settings of the OIDC identity provider whose access tokens the API accepts.')
type oidcSettings = {
  @description('Issuer URL (the "iss" claim).')
  issuer: string
  @description('Expected audience (the "aud" claim).')
  audience: string
  @description('Explicit JWKS URL, or empty to use OIDC discovery.')
  jwksUrl: string
}

@export()
@description('Model-provider switches passed to the API.')
type providerSettings = {
  narrativeProvider: 'stub' | 'anthropic'
  @description('Anthropic model id, or empty for the application default.')
  anthropicModel: string
  decisionProvider: 'deterministic' | 'jev'
  jevBaseUrl: string
  jevModel: string
}

@export()
@description('CPU (cores, as a decimal string) and memory of one replica.')
type containerResources = {
  cpu: '0.25' | '0.5' | '0.75' | '1' | '1.5' | '2'
  memory: '0.5Gi' | '1Gi' | '1.5Gi' | '2Gi' | '3Gi' | '4Gi'
}
