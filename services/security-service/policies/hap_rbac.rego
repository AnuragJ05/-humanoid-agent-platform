package hap.rbac

# Inputs:
#   input.user.roles       : list[string]
#   input.user.permissions : list[string]
#   input.action           : string  (capability)
#   input.resource         : { env: string, blast_radius: int, ... }
#
# Outputs:
#   allow     : bool
#   require_two_person : bool
#   reasons   : list[string]

default allow = false
default require_two_person = false

# Admin shortcut.
allow {
  input.user.roles[_] == "admin"
}

# Permission grants the action directly.
allow {
  input.user.permissions[_] == input.action
}

# Wildcard permission.
allow {
  input.user.permissions[_] == "*"
}

# Two-person rule for prod + irreversible.
require_two_person {
  input.action == "execution:k8s.delete:prod"
}
require_two_person {
  input.action == "execution:terraform.apply:prod"
}
require_two_person {
  endswith(input.action, ":prod")
  contains(input.action, "delete")
}
require_two_person {
  input.resource.env == "prod"
  input.resource.reversibility == "irreversible"
}

# Phase 12: connector-mediated writes against production must be co-signed.
require_two_person {
  input.action == "connector:github.write"
  input.resource.env == "prod"
  contains(lower(input.resource.target), "main")
}
require_two_person {
  input.action == "execution:k8s.write"
  input.resource.env == "prod"
}
require_two_person {
  input.action == "execution:docker.write"
  input.resource.env == "prod"
}

reasons[msg] {
  not allow
  msg := sprintf("missing permission: %s", [input.action])
}
reasons[msg] {
  require_two_person
  msg := "policy requires two distinct approvers"
}
