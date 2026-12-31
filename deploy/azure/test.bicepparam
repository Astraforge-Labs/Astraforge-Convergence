using 'main.bicep'

param name = 'astraforge-test'
param stage = 'test'
param host = 'astraforge-test.example.com'
param image = readEnvironmentVariable('ASTRAFORGE_IMAGE')
param registry = readEnvironmentVariable('ASTRAFORGE_REGISTRY', '')
param release = readEnvironmentVariable('ASTRAFORGE_RELEASE')
param activeRevision = readEnvironmentVariable('ASTRAFORGE_ACTIVE_REVISION', '')
param postgresPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD')
param alertEmail = 'platform-team@example.com'
param entrance = 'front-door'
param postgresSku = 'Standard_D2ds_v5'
param postgresStorageGB = 64
param highAvailability = false
param replicas = 1
param backupDays = 14
