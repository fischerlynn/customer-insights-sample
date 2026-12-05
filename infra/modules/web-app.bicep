// The web container app: nginx serving the SPA and reverse-proxying /api to the API.
// The only externally reachable workload. Its identity can pull its image and nothing else.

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

@description('Full image reference, e.g. <registry>.azurecr.io/insights-web:1.0.0.')
param image string

@description('Registry login server the image is pulled from.')
param registryServer string

@description('Web identity (image pull only).')
param identity identityInfo

@description('Base URL nginx proxies /api to: the API\'s address inside the environment.')
param apiUpstream string

@description('OIDC authority the SPA signs in against.')
param oidcAuthority string

@description('OIDC client id of the SPA (public client, authorization code + PKCE).')
param oidcClientId string

@description('Minimum number of replicas.')
@minValue(0)
@maxValue(30)
param minReplicas int

@description('Maximum number of replicas.')
@minValue(1)
@maxValue(30)
param maxReplicas int

@description('Build identifier shown in the footer: the web image tag. The container refuses anything outside [A-Za-z0-9._-]{1,40}.')
@minLength(1)
@maxLength(40)
param buildCommit string

@description('Show the guided tour panel (hosted demo).')
param demoGuide bool

@description('CPU and memory of one replica.')
param resources containerResources

resource web 'Microsoft.App/containerApps@2026-07-01' = {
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
        targetPort: 8080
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
    }
    template: {
      containers: [
        {
          name: 'web'
          image: image
          resources: {
            cpu: json(resources.cpu)
            memory: resources.memory
          }
          env: [
            { name: 'API_UPSTREAM', value: apiUpstream }
            { name: 'OIDC_AUTHORITY', value: oidcAuthority }
            { name: 'OIDC_CLIENT_ID', value: oidcClientId }
            { name: 'BUILD_COMMIT', value: buildCommit }
            { name: 'DEMO_GUIDE', value: demoGuide ? 'on' : 'off' }
          ]
          probes: [
            {
              type: 'Liveness'
              tcpSocket: {
                port: 8080
              }
              periodSeconds: 15
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/config.json'
                port: 8080
              }
              periodSeconds: 10
            }
          ]
        }
      ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
        rules: [
          {
            name: 'http-concurrency'
            http: {
              metadata: {
                concurrentRequests: '100'
              }
            }
          }
        ]
      }
    }
  }
}

@description('Public HTTPS URL of the web app.')
output url string = 'https://${web.properties.configuration.ingress.fqdn}'

@description('App name.')
output name string = web.name
