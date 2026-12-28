using 'main.bicep'

param name = 'astraforge-dev'
param stage = 'dev'
param host = 'astraforge-dev.example.com'
param image = readEnvironmentVariable('ASTRAFORGE_IMAGE')
param registry = readEnvironmentVariable('ASTRAFORGE_REGISTRY', '')
param release = readEnvironmentVariable('ASTRAFORGE_RELEASE')
param activeRevision = readEnvironmentVariable('ASTRAFORGE_ACTIVE_REVISION', '')
param postgresPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD')
param alertEmail = 'platform-team@example.com'
param entrance = 'direct'
param allowedNetworks = [] // add your own network, for example '203.0.113.0/24'. An empty list lets nobody in
param postgresSku = 'Standard_B2s'
param postgresStorageGB = 32
param highAvailability = false
param replicas = 1
param backupDays = 7
