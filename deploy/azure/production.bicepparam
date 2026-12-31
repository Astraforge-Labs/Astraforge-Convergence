using 'main.bicep'

param name = 'astraforge-prod'
param stage = 'production'
param host = 'astraforge.example.com'
param image = readEnvironmentVariable('ASTRAFORGE_IMAGE')
param registry = readEnvironmentVariable('ASTRAFORGE_REGISTRY', '')
param release = readEnvironmentVariable('ASTRAFORGE_RELEASE')
param activeRevision = readEnvironmentVariable('ASTRAFORGE_ACTIVE_REVISION', '')
param postgresPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD')
param alertEmail = 'platform-team@example.com'
param entrance = 'front-door'
param postgresSku = 'Standard_D4ds_v5'
param postgresStorageGB = 256
param highAvailability = true
param replicas = 2
param backupDays = 35
