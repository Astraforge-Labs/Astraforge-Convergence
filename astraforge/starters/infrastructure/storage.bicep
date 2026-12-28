// Azure storage account with public access off, TLS 1.2 and no shared keys.
@minLength(3)
@maxLength(24)
param name string
param location string = resourceGroup().location
param tags object = {
  owner: 'platform'
  environment: 'test'
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: name
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: {
    name: 'Standard_ZRS'
  }
  properties: {
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: 'Disabled'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
  }
}

output id string = storage.id
