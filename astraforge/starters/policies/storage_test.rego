# Tests for storage.rego. Run them with: opa test policies
package astraforge.storage_test

import data.astraforge.storage

plan(after) := {"resource_changes": [{
	"address": "azurerm_storage_account.main",
	"type": "azurerm_storage_account",
	"change": {"actions": ["create"], "after": after},
}]}

test_private_is_allowed if count(storage.deny) == 0 with input as plan({"public_network_access_enabled": false})

test_public_is_denied if count(storage.deny) == 1 with input as plan({"public_network_access_enabled": true})

test_missing_value_is_denied if count(storage.deny) == 1 with input as plan({})
