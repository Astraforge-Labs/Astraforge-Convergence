# Tests for tags.rego. Run them with: opa test policies
package astraforge.tags_test

import data.astraforge.tags

plan(value) := {"resource_changes": [{
	"address": "azurerm_resource_group.main",
	"type": "azurerm_resource_group",
	"change": {"actions": ["create"], "after": {"tags": value}},
}]}

test_complete_tags_are_allowed if count(tags.deny) == 0 with input as plan({"owner": "platform", "environment": "test"})

test_one_missing_tag_is_denied if count(tags.deny) == 1 with input as plan({"owner": "platform"})

test_no_tags_are_denied if count(tags.deny) == 1 with input as plan(null)
