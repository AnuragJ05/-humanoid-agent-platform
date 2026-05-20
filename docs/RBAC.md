# RBAC — Role & Permission Matrix

Capabilities are namespaced strings: `<service>:<resource>.<action>[:<qualifier>]`.

## Built-in roles

| Role          | Description                                              |
|---------------|----------------------------------------------------------|
| `admin`       | Full access incl. user/role management, kill-switch.     |
| `developer`   | Code, build, deploy to non-prod. Approvals for prod.     |
| `qa`          | Test execution, test data, no infra changes.             |
| `devops`      | Infra, K8s, Terraform; needs 2-person approval for prod. |
| `manager`     | View all, approve high-risk ops for their team.          |
| `scrum_master`| Read Jira/Sprints, generate reports, no execution.       |
| `hr`          | HR connectors, no engineering access.                    |
| `support`     | Read-only across systems + create tickets.               |
| `readonly`    | Read everything, execute nothing.                        |

## Permission matrix (excerpt)

| Capability                              | admin | developer | qa | devops | manager | scrum | hr | support | readonly |
|-----------------------------------------|:-----:|:---------:|:--:|:------:|:-------:|:-----:|:--:|:-------:|:--------:|
| `agent:plan`                            |  ✅   |    ✅     | ✅ |  ✅    |   ✅    |  ✅   | ✅ |   ✅    |    ✅    |
| `agent:execute`                         |  ✅   |    ✅     | ✅ |  ✅    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:shell.run`                   |  ✅   |    ✅     | ✅ |  ✅    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:git.read`                    |  ✅   |    ✅     | ✅ |  ✅    |   ✅    |  ✅   | ❌ |   ✅    |    ✅    |
| `execution:git.write:non-main`          |  ✅   |    ✅     | ❌ |  ✅    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:git.force-push`              |  ✅   |    ❌     | ❌ |  ❌    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:k8s.read`                    |  ✅   |    ✅     | ✅ |  ✅    |   ✅    |  ❌   | ❌ |   ✅    |    ✅    |
| `execution:k8s.apply:non-prod`          |  ✅   |    ✅     | ❌ |  ✅    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:k8s.apply:prod`              |  ✅   |    ❌     | ❌ |  ✅*   |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:k8s.delete:prod`             |  ✅*  |    ❌     | ❌ |  ✅**  |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:terraform.apply:prod`        |  ✅*  |    ❌     | ❌ |  ✅**  |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `execution:db.write`                    |  ✅*  |    ✅*    | ❌ |  ❌    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `connector:jira.read`                   |  ✅   |    ✅     | ✅ |  ✅    |   ✅    |  ✅   | ❌ |   ✅    |    ✅    |
| `connector:jira.write`                  |  ✅   |    ✅     | ✅ |  ✅    |   ✅    |  ✅   | ❌ |   ✅    |    ❌    |
| `connector:slack.send`                  |  ✅   |    ✅     | ✅ |  ✅    |   ✅    |  ✅   | ✅ |   ✅    |    ❌    |
| `connector:hr.read`                     |  ✅   |    ❌     | ❌ |  ❌    |   ✅    |  ❌   | ✅ |   ❌    |    ❌    |
| `approval:execute`                      |  ✅   |    ❌     | ❌ |  ❌    |   ✅    |  ❌   | ❌ |   ❌    |    ❌    |
| `approval:execute:irreversible`         |  ✅   |    ❌     | ❌ |  ❌    |   ✅    |  ❌   | ❌ |   ❌    |    ❌    |
| `audit:read`                            |  ✅   |    ❌     | ❌ |  ❌    |   ✅    |  ❌   | ❌ |   ❌    |    ❌    |
| `admin:users.manage`                    |  ✅   |    ❌     | ❌ |  ❌    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |
| `admin:kill_switch`                     |  ✅   |    ❌     | ❌ |  ❌    |   ❌    |  ❌   | ❌ |   ❌    |    ❌    |

`✅*` = requires single approval. `✅**` = requires two-person approval.

## Custom roles

Defined in `db/init/002_roles.sql` and editable at runtime via `auth-service` admin API. The frontend Security Center provides a UI matrix editor.

## Evaluation order

1. Deny if user is disabled or tenant is suspended.
2. Allow if user has `admin` role.
3. Evaluate OPA policy `hap.rbac.allow` against `(user, capability, resource_attrs)`.
4. If `caution+` risk, additionally require an active approval.
