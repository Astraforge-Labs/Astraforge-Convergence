# Storage accounts must not be reachable from the public internet.
package astraforge.storage

deny contains message if {
	some resource in input.resource_changes
	resource.type == "azurerm_storage_account"
	some action in resource.change.actions
	action in {"create", "update"}
	object.get(resource.change.after, "public_network_access_enabled", true) == true
	message := sprintf("%s allows public network access", [resource.address])
}
