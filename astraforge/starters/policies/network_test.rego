# Tests for network.rego. Run them with: opa test policies
package astraforge.network_test

import data.astraforge.network

plan(source, port) := {"resource_changes": [{
	"address": "azurerm_network_security_rule.main",
	"type": "azurerm_network_security_rule",
	"change": {"actions": ["create"], "after": {
		"direction": "Inbound",
		"access": "Allow",
		"source_address_prefix": source,
		"destination_port_range": port,
	}},
}]}

test_known_source_is_allowed if count(network.deny) == 0 with input as plan("10.0.0.0/24", "3389")

test_web_port_is_allowed if count(network.deny) == 0 with input as plan("Internet", "443")

test_open_remote_desktop_is_denied if count(network.deny) == 1 with input as plan("*", "3389")
