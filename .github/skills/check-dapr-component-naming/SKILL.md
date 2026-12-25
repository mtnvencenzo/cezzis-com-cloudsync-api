---
name: check-dapr-component-naming
description: 'Check that every Dapr component name this repo adds or renames is unique across all Cezzis repos, for prod (shared Azure Container Apps environment) and for k8s (the shared cezzis namespace). Use whenever a Dapr pubsub, binding, state store or secret store component is added, renamed or copied from another repo, and before finishing any change that touches .iac/dapr or a pubsub/bindings component name in Terraform or config.'
argument-hint: 'The component name(s) being added or renamed.'
user-invocable: true
---

# Check Dapr Component Naming

**A Dapr component name must be unique across every Cezzis repo, not just within this one.** `scopes` only say which app can use a component; they do not make the name per-app.

| Where | Why a name clashes | What happens |
| --- | --- | --- |
| **Prod** (Azure Container Apps) | Every app's Terraform creates its components in the one shared Container Apps environment (`cae-vec-eus-glo-shared-001`), and Dapr component names are unique per environment. | The second repo to apply fails: `a resource with the ID ".../daprComponents/<name>" already exists - to be managed via Terraform this resource needs to be imported into the State`. |
| **k8s** (local cluster `k8s-dep-loc`, cloud cluster `k8s-dep-cloudsync`) | Every app's manifests are applied to the same `cezzis` namespace of that cluster. | No error: the later apply silently overwrites the earlier component, so one app loses its scopes or backend. |

This happened with `pubsub-app-logs-topic`, which the Accounts API and the Cocktails API both declared; the Cocktails API's is now `pubsub-cocktails-app-logs-topic`.

## Rules

1. **Name every component for its owning app unless it is truly the only one.** Shared topics and queues keep their own broker names (the Service Bus topic, RabbitMQ exchange or queue, for example `app-logs-topic`); only the Dapr component name is per app: `pubsub-<app>-<purpose>-topic`, `bindings-<app>-<purpose>-queue`. Existing names stay as they are (renaming a deployed component recreates it); new or colliding ones follow this rule.
2. **One name, every place.** The component name is the same string in: the `.iac/dapr/k8s-dep-loc/` manifest (file name, `metadata.name`, kustomization entry), the `.iac/dapr/k8s-dev-loc/` manifest used by local `dapr run`, the `.iac/dapr/k8s-dep-cloudsync/` manifest if the repo has one, the Terraform variable default and its `dapr_components` entry (prod), and the app config that selects it (ConfigMap, `.env`, `appsettings.json`, `AppOptions`). The file name matches `metadata.name`.
3. **Never reuse a sibling repo's manifest unchanged.** When copying a component from another repo, change `metadata.name`, the file name and `scopes` together.
4. **Do not import around a collision.** If the other repo owns the component, give this repo its own name. Importing a shared component into a second Terraform state makes two states fight over one resource.

## Steps

1. List the component names you are adding or renaming and where each appears (rule 2).
2. Run the check across all sibling repos (read-only, no network):

   ```bash
   python3 .github/skills/check-dapr-component-naming/check_dapr_component_names.py
   ```

   Pass `--repos-dir <folder>` only if the repos are not siblings of this one. It reports every name defined by more than one repo, separately for prod Terraform and for each k8s manifest folder, and warns about any k8s component without `scopes`. `ERROR` means rename before going on.
3. Confirm each component's `scopes` list only the app that uses it (the app id in this repo's Deployment annotations or Container App).
4. Confirm the name in the app config equals the component name exactly; a mismatch fails at runtime, not at deploy.
5. Re-run the script; it must print `OK`. Report the names checked in the final answer.

Never run `terraform apply` or `kubectl apply` for this check; the pipeline and ArgoCD apply.
