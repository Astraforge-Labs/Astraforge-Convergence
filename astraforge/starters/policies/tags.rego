# Resources that support tags must say who owns them and which environment they belong to.
package astraforge.tags

required := {"owner", "environment"}

deny contains message if {
	some resource in input.resource_changes
	some action in resource.change.actions
	action in {"create", "update"}
	"tags" in object.keys(resource.change.after)
	present := {name | some name, value in object.union({}, tags(resource)); value != ""}
	missing := required - present
	count(missing) > 0
	message := sprintf("%s is missing tags: %s", [resource.address, concat(", ", sort(missing))])
}

tags(resource) := resource.change.after.tags if resource.change.after.tags != null

tags(resource) := {} if resource.change.after.tags == null
