// AstraForge on Azure: Container Apps, PostgreSQL, Key Vault, storage, a private network and monitoring.
// docs/AZURE.md explains each step. Nothing secret belongs in these files.
targetScope = 'resourceGroup'

@description('A short name for this environment, for example astraforge-test. It becomes part of every name.')
@minLength(3)
@maxLength(16)
param name string

@allowed(['dev', 'test', 'production'])
param stage string

param location string = resourceGroup().location

@description('The address people open, without https://')
param host string

@description('The container image, for example myregistry.azurecr.io/astraforge:0.2.0')
param image string

@description('The name of an Azure Container Registry in this resource group. Leave it empty for a public image.')
param registry string = ''

@description('front-door: only Azure Front Door reaches the app, through a private link. direct: the app has its own address, which only the networks in allowedNetworks may use. An empty list lets nobody in.')
@allowed(['front-door', 'direct'])
param entrance string

@description('For the entrance direct: networks that may reach the app, such as 203.0.113.0/24')
param allowedNetworks string[] = []

@description('Password of the PostgreSQL administrator. Give it at deployment and never save it in a file.')
@secure()
@minLength(24)
param postgresPassword string

@description('Email address that gets alerts')
param alertEmail string

param postgresSku string
param postgresStorageGB int
param highAvailability bool
param replicas int
param backupDays int

@description('Any text that identifies this release. Blue-green updates run two releases side by side.')
param release string

@description('The revision that gets the traffic. Empty for the first deployment.')
param activeRevision string = ''

var production = stage == 'production'
var unique = uniqueString(resourceGroup().id, name)
var tags = { application: 'astraforge', stage: stage }
var addresses = { all: '10.40.0.0/16', apps: '10.40.0.0/23', database: '10.40.2.0/28', endpoints: '10.40.3.0/27' }

// -- network ------------------------------------------------------------------
resource network 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: '${name}-network'
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: [addresses.all] }
    subnets: [
      {
        name: 'apps'
        properties: {
          addressPrefix: addresses.apps
          delegations: [{ name: 'apps', properties: { serviceName: 'Microsoft.App/environments' } }]
        }
      }
      {
        name: 'database'
        properties: {
          addressPrefix: addresses.database
          delegations: [{ name: 'database', properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' } }]
        }
      }
      { name: 'endpoints', properties: { addressPrefix: addresses.endpoints } }
    ]
  }
  resource apps 'subnets' existing = { name: 'apps' }
  resource database 'subnets' existing = { name: 'database' }
  resource endpoints 'subnets' existing = { name: 'endpoints' }
}

var zoneNames = ['${name}.private.postgres.database.azure.com', 'privatelink.vaultcore.azure.net', 'privatelink.file.${environment().suffixes.storage}']

resource zones 'Microsoft.Network/privateDnsZones@2024-06-01' = [for zone in zoneNames: {
  name: zone
  location: 'global'
  tags: tags
}]

resource links 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [for (zone, i) in zoneNames: {
  parent: zones[i]
  name: 'network'
  location: 'global'
  properties: { registrationEnabled: false, virtualNetwork: { id: network.id } }
}]

// -- identity -------------------------------------------------------------------
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${name}-app'
  location: location
  tags: tags
}

resource registryAccount 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = if (!empty(registry)) {
  name: empty(registry) ? 'none' : registry
}

resource mayPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(registry)) {
  name: guid(resourceGroup().id, name, 'AcrPull')
  scope: registryAccount
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
  }
}

// -- master key --------------------------------------------------------------------
resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'af${unique}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: production ? 'premium' : 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: true
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny', bypass: 'None' }
  }
}

resource masterKey 'Microsoft.KeyVault/vaults/keys@2023-07-01' = {
  parent: vault
  name: 'astraforge'
  properties: { kty: production ? 'RSA-HSM' : 'RSA', keySize: 3072, keyOps: ['wrapKey', 'unwrapKey'] }
}

// Key Vault Crypto Service Encryption User: may wrap and unwrap with this one key, and nothing else.
resource mayUseKey 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(masterKey.id, identity.id, 'wrap')
  scope: masterKey
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'e147488a-f6f5-4113-8e2d-b22465e65bf6')
  }
}

// -- files: settings for the app, the owner's settings for administration, and the outside copy of the history ------
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'af${unique}'
  location: location
  tags: tags
  sku: { name: production ? 'Standard_ZRS' : 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    allowSharedKeyAccess: true // Container Apps can mount a file share only with the account key
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny', bypass: 'None' }
  }
  resource files 'fileServices' = {
    name: 'default'
    properties: { shareDeleteRetentionPolicy: { enabled: true, days: 30 } }
    resource shares 'shares' = [for share in shareNames: { name: share, properties: { shareQuota: share == 'backups' ? 200 : 10 } }]
  }
}
var shareNames = ['config', 'owner', 'history', 'backups']

resource endpoints 'Microsoft.Network/privateEndpoints@2024-05-01' = [for (part, i) in ['vault', 'file']: {
  name: '${name}-${part}'
  location: location
  tags: tags
  properties: {
    subnet: { id: network::endpoints.id }
    privateLinkServiceConnections: [{ name: part, properties: { privateLinkServiceId: i == 0 ? vault.id : storage.id, groupIds: [part] } }]
  }
}]

resource endpointNames 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = [for i in range(0, 2): {
  parent: endpoints[i]
  name: 'default'
  properties: { privateDnsZoneConfigs: [{ name: 'zone', properties: { privateDnsZoneId: zones[i + 1].id } }] }
}]

// -- database ----------------------------------------------------------------------------
resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: '${name}-${unique}'
  location: location
  tags: tags
  sku: { name: postgresSku, tier: startsWith(postgresSku, 'Standard_B') ? 'Burstable' : 'GeneralPurpose' }
  properties: {
    version: '17'
    administratorLogin: 'astraforge_admin'
    administratorLoginPassword: postgresPassword
    storage: { storageSizeGB: postgresStorageGB, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: backupDays, geoRedundantBackup: production ? 'Enabled' : 'Disabled' }
    highAvailability: { mode: highAvailability ? 'ZoneRedundant' : 'Disabled' }
    network: { delegatedSubnetResourceId: network::database.id, privateDnsZoneArmResourceId: zones[0].id, publicNetworkAccess: 'Disabled' }
  }
  dependsOn: [links]
}

// -- monitoring ------------------------------------------------------------------------------
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${name}-logs'
  location: location
  tags: tags
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: production ? 90 : 30 }
}

resource vaultLog 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'logs'
  scope: vault
  properties: { workspaceId: logs.id, logs: [{ categoryGroup: 'audit', enabled: true }] }
}

resource postgresLog 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'logs'
  scope: postgres
  properties: { workspaceId: logs.id, logs: [{ category: 'PostgreSQLLogs', enabled: true }] }
}

resource alertGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: '${name}-alerts'
  location: 'global'
  tags: tags
  properties: { groupShortName: 'astraforge', enabled: true, emailReceivers: [{ name: 'owner', emailAddress: alertEmail, useCommonAlertSchema: true }] }
}

resource alerts 'Microsoft.Insights/metricAlerts@2018-03-01' = [for alert in [
  { name: 'database-storage', what: postgres.id, metric: 'storage_percent', namespace: 'Microsoft.DBforPostgreSQL/flexibleServers', over: 80 }
  { name: 'database-processor', what: postgres.id, metric: 'cpu_percent', namespace: 'Microsoft.DBforPostgreSQL/flexibleServers', over: 85 }
  { name: 'app-restarts', what: app.id, metric: 'RestartCount', namespace: 'Microsoft.App/containerApps', over: 3 }
]: {
  name: '${name}-${alert.name}'
  location: 'global'
  tags: tags
  properties: {
    severity: 2
    enabled: true
    scopes: [alert.what]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [{ criterionType: 'StaticThresholdCriterion', name: 'over', metricName: alert.metric, metricNamespace: alert.namespace, operator: 'GreaterThan', threshold: alert.over, timeAggregation: alert.name == 'app-restarts' ? 'Maximum' : 'Average' }]
    }
    actions: [{ actionGroupId: alertGroup.id }]
  }
}]

// -- the app --------------------------------------------------------------------------------------
resource apps 'Microsoft.App/managedEnvironments@2024-10-02-preview' = {
  name: '${name}-apps'
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: { destination: 'log-analytics', logAnalyticsConfiguration: { customerId: logs.properties.customerId, sharedKey: logs.listKeys().primarySharedKey } }
    vnetConfiguration: { infrastructureSubnetId: network::apps.id, internal: false }
    publicNetworkAccess: entrance == 'front-door' ? 'Disabled' : 'Enabled'
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    zoneRedundant: production
  }
  resource shares 'storages' = [for share in shareNames: {
    name: share
    properties: { azureFile: { accountName: storage.name, accountKey: storage.listKeys().keys[0].value, shareName: share, accessMode: share == 'config' ? 'ReadWrite' : 'ReadWrite' } }
    dependsOn: [endpointNames]
  }]
}

var settings = [
  { name: 'ASTRAFORGE_CONFIG', value: '/config' }
  { name: 'ASTRAFORGE_DATA', value: '/tmp/astraforge' }
  { name: 'ASTRAFORGE_KEY_SERVICE', value: 'azure:${vault.properties.vaultUri}keys/${masterKey.name}' }
  { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
]
var identities = { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
var registries = empty(registry) ? [] : [{ server: '${registry}.azurecr.io', identity: identity.id }]

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: name
  location: location
  tags: tags
  identity: identities
  properties: {
    managedEnvironmentId: apps.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Multiple'
      maxInactiveRevisions: 5
      registries: registries
      ingress: {
        external: true
        targetPort: 8080
        transport: 'http'
        allowInsecure: false
        traffic: empty(activeRevision) ? [{ latestRevision: true, weight: 100 }] : [
          { revisionName: activeRevision, weight: 100, label: 'active' }
          { latestRevision: true, weight: 0, label: 'next' }
        ]
        ipSecurityRestrictions: entrance == 'direct' ? map(empty(allowedNetworks) ? [addresses.all] : allowedNetworks, (range, i) => { name: 'allowed-${i}', action: 'Allow', ipAddressRange: range }) : []
      }
    }
    template: {
      revisionSuffix: release
      terminationGracePeriodSeconds: 40
      containers: [{
        name: 'app'
        image: image
        resources: { cpu: json(production ? '1.0' : '0.5'), memory: production ? '2Gi' : '1Gi' }
        env: concat(settings, [
          { name: 'ASTRAFORGE_RELEASE', value: release }
          { name: 'ASTRAFORGE_HISTORY_COPY', value: '/history' }
          { name: 'ASTRAFORGE_OTHER_NAMES', value: '${name}.${apps.properties.defaultDomain},${name}---next.${apps.properties.defaultDomain},${name}---active.${apps.properties.defaultDomain}' }
        ])
        volumeMounts: [{ volumeName: 'config', mountPath: '/config' }, { volumeName: 'history', mountPath: '/history' }]
        probes: [
          { type: 'Liveness', httpGet: { path: '/health/live', port: 8080 }, periodSeconds: 20 }
          { type: 'Readiness', httpGet: { path: '/health/ready', port: 8080 }, periodSeconds: 10 }
          { type: 'Startup', httpGet: { path: '/health/live', port: 8080 }, periodSeconds: 5, failureThreshold: 30 }
        ]
      }]
      scale: { minReplicas: replicas, maxReplicas: replicas + 3, rules: [{ name: 'requests', http: { metadata: { concurrentRequests: '40' } } }] }
      volumes: [{ name: 'config', storageType: 'AzureFile', storageName: 'config' }, { name: 'history', storageType: 'AzureFile', storageName: 'history' }]
    }
  }
  dependsOn: [apps::shares, mayUseKey, mayPull]
}

// Commands that need the database owner. The app itself never gets that file.
resource setup 'Microsoft.App/jobs@2024-03-01' = [for job in [
  { name: 'setup', args: ['server', 'init', '--url', 'https://${host}', '--listen', '0.0.0.0:8080', '--proxies', '${addresses.apps},100.100.0.0/17', '--key-service', 'azure:${vault.properties.vaultUri}keys/${masterKey.name}'] }
  { name: 'update', args: ['server', 'update'] }
  { name: 'activate', args: ['server', 'activate', release] }
  { name: 'check', args: ['server', 'check'] }
  { name: 'backup', args: ['backup', '/backups/{date}.dump'] }
]: {
  name: '${name}-${job.name}'
  location: location
  tags: tags
  identity: identities
  properties: {
    environmentId: apps.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: job.name == 'backup' ? 'Schedule' : 'Manual'
      scheduleTriggerConfig: job.name == 'backup' ? { cronExpression: '17 1 * * *', parallelism: 1, replicaCompletionCount: 1 } : null
      manualTriggerConfig: job.name == 'backup' ? null : { parallelism: 1, replicaCompletionCount: 1 }
      replicaTimeout: 3600
      replicaRetryLimit: 0
      registries: registries
      secrets: job.name == 'setup' ? [{ name: 'admin', value: 'host=${postgres.properties.fullyQualifiedDomainName} user=astraforge_admin dbname=postgres sslmode=require password=${postgresPassword}' }] : []
    }
    template: {
      containers: [{
        name: 'job'
        image: image
        args: job.args
        resources: { cpu: json('0.5'), memory: '1Gi' }
        env: concat(settings, [{ name: 'ASTRAFORGE_OWNER_FOLDER', value: '/owner' }], job.name == 'setup' ? [{ name: 'ASTRAFORGE_POSTGRES_ADMIN', secretRef: 'admin' }] : [])
        volumeMounts: [{ volumeName: 'config', mountPath: '/config' }, { volumeName: 'owner', mountPath: '/owner' }, { volumeName: 'backups', mountPath: '/backups' }]
      }]
      volumes: [for share in ['config', 'owner', 'backups']: { name: share, storageType: 'AzureFile', storageName: share }]
    }
  }
  dependsOn: [apps::shares, mayUseKey, mayPull]
}]

// -- front door ----------------------------------------------------------------------------------------
resource door 'Microsoft.Cdn/profiles@2024-02-01' = if (entrance == 'front-door') {
  name: '${name}-door'
  location: 'global'
  tags: tags
  sku: { name: 'Premium_AzureFrontDoor' }
  properties: { originResponseTimeoutSeconds: 240 }

  resource endpoint 'afdEndpoints' = { name: '${name}-${unique}', location: 'global', properties: { enabledState: 'Enabled' } }

  resource domain 'customDomains' = {
    name: replace(host, '.', '-')
    properties: { hostName: host, tlsSettings: { certificateType: 'ManagedCertificate', minimumTlsVersion: 'TLS12' } }
  }

  resource origins 'originGroups' = {
    name: 'app'
    properties: {
      loadBalancingSettings: { sampleSize: 4, successfulSamplesRequired: 3, additionalLatencyInMilliseconds: 50 }
      healthProbeSettings: { probePath: '/health/ready', probeRequestType: 'GET', probeProtocol: 'Https', probeIntervalInSeconds: 60 }
    }
    resource origin 'origins' = {
      name: 'app'
      properties: {
        hostName: app.properties.configuration.ingress.fqdn
        originHostHeader: app.properties.configuration.ingress.fqdn
        httpsPort: 443
        priority: 1
        weight: 1000
        enforceCertificateNameCheck: true
        sharedPrivateLinkResource: { privateLink: { id: apps.id }, groupId: 'managedEnvironments', privateLinkLocation: location, requestMessage: 'AstraForge front door' }
      }
    }
  }

  resource wall 'securityPolicies' = {
    name: 'wall'
    properties: { parameters: { type: 'WebApplicationFirewall', wafPolicy: { id: firewall.id }, associations: [{ domains: [{ id: door::domain.id }, { id: door::endpoint.id }], patternsToMatch: ['/*'] }] } }
  }
}

resource route 'Microsoft.Cdn/profiles/afdEndpoints/routes@2024-02-01' = if (entrance == 'front-door') {
  parent: door::endpoint
  name: 'all'
  properties: {
    customDomains: [{ id: door::domain.id }]
    originGroup: { id: door::origins.id }
    supportedProtocols: ['Http', 'Https']
    patternsToMatch: ['/*']
    forwardingProtocol: 'HttpsOnly'
    httpsRedirect: 'Enabled'
    linkToDefaultDomain: 'Disabled'
  }
  dependsOn: [door::origins::origin]
}

resource firewall 'Microsoft.Network/frontDoorWebApplicationFirewallPolicies@2024-02-01' = if (entrance == 'front-door') {
  name: 'af${unique}'
  location: 'global'
  tags: tags
  sku: { name: 'Premium_AzureFrontDoor' }
  properties: {
    policySettings: { enabledState: 'Enabled', mode: 'Prevention', requestBodyCheck: 'Enabled' }
    customRules: { rules: [{
      name: 'ManyRequests'
      priority: 10
      ruleType: 'RateLimitRule'
      rateLimitDurationInMinutes: 1
      rateLimitThreshold: 2000
      matchConditions: [{ matchVariable: 'RequestUri', operator: 'Contains', matchValue: ['/'] }]
      action: 'Block'
    }] }
    managedRules: { managedRuleSets: [{ ruleSetType: 'Microsoft_BotManagerRuleSet', ruleSetVersion: '1.1', ruleGroupOverrides: [] }] }
  }
}

output appAddress string = app.properties.configuration.ingress.fqdn
output frontDoorAddress string = entrance == 'front-door' ? door::endpoint.properties.hostName : ''
output domainCheck string = entrance == 'front-door' ? door::domain.properties.validationProperties.validationToken : ''
