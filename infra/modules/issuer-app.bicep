// Demonstration sign-in service (the repository's issuer/ in password mode).
//
// For a hosted demo only: it signs in a fixed set of demo users against synthetic data, and
// it is NOT a production identity provider. A real deployment sets oidcIssuer to a real
// provider and leaves deployDemoIssuer false, in which case this module is not deployed.
//
// One replica, always: the signing key and the authorization codes live in memory, so a
// second replica would reject tokens and codes issued by the first. A restart signs every
// user out; the API picks up the new key from the JWKS endpoint.

import { identityInfo, containerResources } from 'types.bicep'

@description('Azure region for the app.')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Container app name.')
@maxLength(32)
param appName string

@description('Container Apps environment resource id.')
param environmentId string

@description('Workload profile the app runs on.')
param workloadProfileName string

@description('Full image reference, e.g. <registry>.azurecr.io/insights-issuer:1.0.0.')
param image string

@description('Registry login server the image is pulled from.')
param registryServer string

@description('Identity used to pull the image. The service itself calls no Azure API.')
param identity identityInfo

@description('Public HTTPS URL of this service: the "iss" claim of the tokens it issues.')
param issuerUrl string

@description('Origin of the web app (scheme and host, no path). Sign-in redirects only to <origin>/auth/callback.')
param webOrigin string

@description('Audience written into access tokens; must equal the audience the API requires.')
param tokenAudience string

@description('OIDC client id of the SPA.')
param clientId string

@secure()
@description('Password hashes of the demo users: comma-separated username=scrypt:... pairs from `python -m dev_issuer.passwords`. Hashes only, never passwords.')
param passwordHashes string

@description('CPU and memory of the replica.')
param resources containerResources

resource issuer 'Microsoft.App/containerApps@2026-07-01' = {
  name: appName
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
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 9000
        transport: 'auto'
        // HTTP requests are redirected to HTTPS by the platform.
        allowInsecure: false
      }
      registries: [
        {
          server: registryServer
          identity: identity.id
        }
      ]
      secrets: [
        {
          name: 'demo-user-password-hashes'
          value: passwordHashes
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'issuer'
          image: image
          resources: {
            cpu: json(resources.cpu)
            memory: resources.memory
          }
          env: [
            { name: 'ISSUER_URL', value: issuerUrl }
            { name: 'ALLOWED_WEB_ORIGINS', value: webOrigin }
            { name: 'TOKEN_AUDIENCE', value: tokenAudience }
            { name: 'CLIENT_ID', value: clientId }
            { name: 'DEMO_USER_PASSWORD_HASHES', secretRef: 'demo-user-password-hashes' }
          ]
          probes: [
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: 9000
              }
              periodSeconds: 15
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: 9000
              }
              periodSeconds: 10
            }
          ]
        }
      ]
      scale: {
        // Exactly one replica: see the note at the top of this file.
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
}

@description('Public HTTPS URL of the sign-in service, as the platform assigned it.')
output url string = 'https://${issuer.properties.configuration.ingress.fqdn}'

@description('App name.')
output name string = issuer.name
