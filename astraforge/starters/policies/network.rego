# Security rules must not open management ports to the internet.
package astraforge.network

open_sources := {"*", "0.0.0.0/0", "Internet"}

management_ports := {"22", "3389", "*"}

deny contains message if {
	some resource in input.resource_changes
	resource.type == "azurerm_network_security_rule"
	rule := resource.change.after
	rule.direction == "Inbound"
	rule.access == "Allow"
	rule.source_address_prefix in open_sources
	rule.destination_port_range in management_ports
	message := sprintf("%s opens port %s to the internet", [resource.address, rule.destination_port_range])
}
