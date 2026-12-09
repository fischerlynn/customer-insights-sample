# Azure infrastructure (Bicep)

> **Status: deployed as a hosted demo, most recently at commit `3bfad06` (2026-12-07).** On 2026-12-04 these templates were deployed to a
> personal subscription (West US 2) with `deployDemoIssuer` and `seedDemoData` on, and the
> running application was tested through its public address. That one run found and fixed
> real faults; [What the first deployment found](#what-the-first-deployment-found) lists them,
> [What the deployment verified](#what-the-deployment-verified) says what now rests on
> evidence, and [What remains unverified](#what-remains-unverified) says what does not. One
> run of one small configuration is not a production track record. That run was of the
> an earlier version. On 2026-12-05 commit `9da6a8b`, with the
> [settings added in that version](#settings-added-in-this-version), was deployed to the same
> demo, its data reset and re-seeded, and the browser suite passed there; see
> [This version (`9da6a8b`)](#this-version-9da6a8b). On 2026-12-07 commit `3bfad06` was
> deployed the same way, with no template or migration changes; the main README's
> [What was and was not verified](../README.md#what-was-and-was-not-verified) says what was
> run there. Below, "this version" means `9da6a8b`.

This folder describes how the sample runs on Azure Container Apps with managed identities
and Azure Database for PostgreSQL flexible server. By default a deployment points at a real
identity provider and this repository's demonstration OIDC issuer is **not** part of it. For
a hosted demo only, `deployDemoIssuer = true` adds that issuer in password mode instead.

## Files

| Path | Purpose |
|---|---|
| `main.bicep` | Entry point (resource group scope). Parameters, naming, wiring of the modules, outputs. |
| `main.bicepparam` | Example parameters. Placeholders only: fake GUIDs and a documentation domain. |
| `bicepconfig.json` | Linter configuration: core rules on, at warning or error level. |
| `modules/network.bicep` | Virtual network, subnets, NSGs, private DNS zones. |
| `modules/monitoring.bicep` | Log Analytics workspace. |
| `modules/identities.bicep` | User-assigned managed identities: `api`, `migrate`, `web`. |
| `modules/registry.bicep` | Container registry (admin user off) and AcrPull assignments. |
| `modules/postgres.bicep` | PostgreSQL flexible server, Entra admin, `insights` database, private endpoint. |
| `modules/keyvault.bicep` | Key Vault for the optional provider keys, private endpoint, per-secret RBAC. |
| `modules/container-env.bicep` | Container Apps environment (workload profiles, VNet-integrated). |
| `modules/api-app.bicep` | The API container app (internal ingress). |
| `modules/web-app.bicep` | The web container app (external ingress). |
| `modules/migration-job.bicep` | Manually triggered job: `alembic upgrade head` (and, for a hosted demo, creating the two demo tenants). |
| `modules/issuer-app.bicep` | Hosted demo only: the demonstration sign-in service in password mode (external ingress, one replica). |
| `modules/seed-job.bicep` | Hosted demo only: manually triggered job that loads the synthetic demo data as the API identity. |
| `modules/types.bicep` | Shared user-defined types. |
| `scripts/bootstrap-db.sql` | One-time SQL an Entra database administrator runs to map identities to roles. |
| `scripts/validate.sh` | Offline build and lint, run in the Azure CLI container. |

## What gets created

```mermaid
flowchart LR
  user([Browser]) -->|HTTPS| web

  subgraph vnet[Virtual network]
    subgraph apps[snet-apps: Container Apps environment]
      web[web<br/>external ingress :8080]
      api[api<br/>internal ingress :8000]
      job[[migrate job<br/>alembic upgrade head]]
    end
    subgraph pe[snet-private]
      pgpe((PE: PostgreSQL))
      kvpe((PE: Key Vault))
    end
  end

  web -->|/api proxy, inside the environment| api
  api -->|Entra token as id-api| pgpe
  job -->|Entra token as id-migrate| pgpe
  api -.->|Key Vault references| kvpe
  pgpe --- pg[(PostgreSQL flexible server<br/>Entra auth only, no public access)]
  kvpe --- kv[(Key Vault<br/>RBAC, purge protection)]

  acr[(Container registry<br/>admin user off)] -.->|AcrPull per identity| apps
  apps -.->|logs| law[(Log Analytics)]
  idp([External OIDC provider]) -.->|JWKS| api
```

| Resource | Notes |
|---|---|
| Virtual network | `snet-apps` (default /23) delegated to `Microsoft.App/environments`; `snet-private` (/27) for private endpoints. An NSG on each; the private subnet only accepts 5432 and 443 from `snet-apps`. |
| Private DNS zones | `privatelink.postgres.database.azure.com` and `privatelink.vaultcore.azure.net` (Key Vault), linked to the network. |
| Log Analytics | Container Apps logs. 30 days retention and a 1 GB/day ingestion cap by default. |
| Container registry | Basic SKU, admin user and anonymous pull disabled. |
| Managed identities | `id-insights-api-*`, `id-insights-migrate-*`, `id-insights-web-*`. |
| PostgreSQL flexible server | v17, Burstable `Standard_B1ms`, 32 GiB, 7-day backups by default. Entra-only auth, `require_secure_transport=on`, TLS 1.2 minimum, public access disabled. Database `insights`. Zone-redundant HA opt-in. |
| Key Vault | RBAC authorization, soft delete, purge protection, public access disabled. Secrets only for keys that were supplied. |
| Container Apps environment | Workload profiles (Consumption), VNet-integrated, app-to-app traffic encrypted. |
| `api` app | Internal ingress, port 8000, `/healthz` liveness, `/readyz` readiness, HTTP-concurrency scale rule. |
| `web` app | External HTTPS ingress, port 8080. |
| `migrate` job | Manual trigger, API image, migration identity, no automatic retries. |
| `issuer` app (hosted demo only) | External HTTPS ingress, port 9000, exactly one replica. Created only when `deployDemoIssuer = true`; the template refuses to deploy it without password hashes. |
| `seed` job (hosted demo only) | Manual trigger, API image, API identity, the same model providers and Key Vault references as the API. Created only when `seedDemoData = true`. |

Names follow `<type>-insights-<environmentName>-<suffix>`, where the six-character suffix is
derived from the subscription, resource group and environment name. Every resource carries
the tags `application`, `environment` and `managed-by`, plus any `extraTags`.

## Security choices

**Identities instead of passwords.** The PostgreSQL server has password authentication
switched off and is created without an administrator password at all. The API and the
migration job connect as their own user-assigned managed identities and present a Microsoft
Entra access token as the password; nothing database-related is stored as a secret. The
connection strings (`DATABASE_URL`, `MIGRATION_DATABASE_URL`) contain only the role name,
host and database.

**Separate identities, separate rights.** The split mirrors the local roles
(`db/init/01-roles.sh`):

| Local role | Azure | Can do |
|---|---|---|
| `insights_owner` | `id-insights-migrate-*` | Owns every schema object it creates; used only by the manually started migration job. |
| `insights_app` | `insights_app` (NOLOGIN group) | Receives the table privileges that migrations grant. |
| `insights_api` | `id-insights-api-*` | Member of `insights_app` (inherit, no `SET ROLE`), `NOBYPASSRLS`, no `CREATEROLE`/`CREATEDB`, no schema rights. |

So the identity that serves requests cannot change the schema or bypass row-level security,
and the identity that can change the schema is not running while requests are served. A third
identity, `id-insights-web-*`, exists so the web app can pull its image without holding the
API's database or Key Vault rights. The database administrator is an Entra **group** passed as
a parameter, so people are added and removed in Entra ID, not in the template.

**Private database.** The server has `publicNetworkAccess: Disabled` and is reachable only
through a private endpoint in `snet-private`, whose NSG admits 5432 only from the Container
Apps subnet.

*Private endpoint rather than VNet injection (delegated subnet).* Both keep the database off
the internet. Private endpoint was chosen because:

- the server can't be moved into or out of a virtual network after it is created, while a
  private endpoint server can gain more endpoints later (for example from a hub network or a
  second spoke) without being rebuilt;
- it doesn't use a whole delegated subnet per server, only one address in a shared subnet;
- it is the same Private Link pattern used for Key Vault here, with the standard
  `privatelink.*` DNS zones, so there is one way to reach PaaS services privately.

The cost is an hourly private endpoint charge plus per-GB processing, and the subnet needs
`privateEndpointNetworkPolicies` enabled for the NSG to apply (set here).

**Internal API ingress.** The API's ingress is `external: false`: it has no public address
and is reachable only from inside the Container Apps environment. The browser talks only to
the web app, whose nginx proxies `/api` to the API's internal FQDN. The environment encrypts
app-to-app traffic (`peerTrafficConfiguration.encryption`), which is why the API accepts plain
HTTP from inside the environment.

**Secrets in Key Vault.** The only secrets are the optional model-provider keys. They are
`@secure()` parameters, written to Key Vault through Resource Manager, and referenced from the
API as Key Vault-backed Container Apps secrets resolved by the API identity. That identity has
**Key Vault Secrets User on each individual secret**, not on the vault. If a key parameter is
empty, no secret, role assignment or app secret is created and the matching provider is forced
to its offline default (`stub`, `deterministic`). No output contains a secret, and the Log
Analytics shared key is read inside the environment module and passed nowhere else.

**Demonstration sign-in, for a hosted demo only.** With `deployDemoIssuer = true` the
templates deploy `issuer/` in password mode and point the API and the SPA at it. Each of the
four fixed demo accounts needs its password; only scrypt hashes reach Azure, as a `@secure()`
parameter stored as a Container Apps secret, and the template fails at the start if they are
missing, so the open, password-less mode used locally cannot be deployed by accident. Failed
sign-ins are throttled per account and overall. It runs as exactly one replica because its
signing key and authorization codes live in memory; a restart signs everyone out. It issues
tokens for synthetic demo tenants and nothing else, and it is labelled on its own page as
not being a production identity provider. It pulls its image with the web identity, which
can pull images and do nothing else. Known limit: because the account names are public, a
stranger can lock a demo account for a few minutes at a time by guessing passwords.

**Least privilege elsewhere.** AcrPull is scoped to the registry. The template grants no
AcrPush and no data-plane rights to any person: pushing images and reading secrets are
separate, deliberate grants. The registry has no admin user. The vault has purge protection.

## Settings added in this version

| Parameter or setting | Where it goes | Notes |
|---|---|---|
| `decisionDailyCallLimit` (int, default `200`, minimum `0`) | `DECISION_DAILY_CALL_LIMIT` on the API app, the migration job and the seed job | Decision-model calls each workspace may make per UTC day, enforced only when `decisionProvider = 'jev'`. `0` means unlimited. Usage is counted from the audit log, so resetting a workspace does not clear it. |
| `demoGuide` (bool, default `false`) | `DEMO_GUIDE` (`on` or `off`) on the web app | Shows the guided tour panel. `main.bicepparam` sets it to `true`, because that file describes the hosted demo; leave it `false` anywhere else. |
| `BUILD_COMMIT` (not a parameter) | API app and both jobs: `apiImageTag`. Web app: `webImageTag` | The build stamp shown by `/healthz`, `/api/v1/me` and the web footer. The web container refuses to start unless it matches `[A-Za-z0-9._-]{1,40}`, so `webImageTag` is now limited to 40 characters. Tag images with the commit id to make the stamp meaningful. |

The web app's nginx proxies the build event stream (`/api/v1/builds/{id}/events`) with
buffering off and a 300 s read timeout. On the hosted demo at `9da6a8b` the live-build
browser test received the stream through Container Apps ingress and this proxy; longer
builds near the timeouts were not tried (see [What remains unverified](#what-remains-unverified)).

**Migration `0002_build_record` must run before the new API image serves traffic.** The new
API reads and writes the `builds` and `build_stages` tables and `profiles.build_id`, which
the old schema does not have. The template moves the API app and the migration job to
`apiImageTag` in the same deployment, so run the migration first: point only the migration
job at the new image (for example `az containerapp job update --image ...` on the job),
start it and check that it succeeded, then deploy the template with the new tags. The
migration only adds two tables and a nullable column, so the API still on the previous
image keeps working against the new schema in the meantime.

## Deployment order

These are the steps for a deployment against a real identity provider. The hosted demo
followed the same order with the differences listed under [Hosted demo](#hosted-demo); steps
0 and 6 as written here (an administrator group, an external identity provider) have not
been run.

0. **Prerequisites.** A resource group; the resource providers `Microsoft.App`,
   `Microsoft.DBforPostgreSQL`, `Microsoft.Network`, `Microsoft.KeyVault`,
   `Microsoft.ContainerRegistry`, `Microsoft.OperationalInsights` and
   `Microsoft.ManagedIdentity` registered; a deploying principal that can create role
   assignments (Owner, or Contributor plus Role Based Access Control Administrator); an Entra
   group for database administrators; an API and an SPA registration in your identity
   provider (audience = `oidcAudience`, SPA redirect URI added in step 6).
1. **Phase 1: foundation.** Copy `main.bicepparam` to an untracked file, fill in real values,
   keep `deployApps = false`, and deploy it to the resource group, e.g.
   `az deployment group create -g <rg> -f infra/main.bicep -p <your>.bicepparam`. Pass provider
   keys, if any, on the command line from a secret store, never in the file.
2. **Images.** Build and push `insights-api:<tag>` and `insights-web:<tag>` to the registry
   with `docker build` and `docker push`. Whoever pushes needs AcrPush, granted separately.
   `az acr build` does not work for these Dockerfiles: the registry's build service rejected
   `HEALTHCHECK --start-interval`.
3. **Bootstrap the database roles.** From a machine that can reach the private endpoint (a
   temporary jump host or a Cloud Shell attached to the network; the server has no public
   access), or by opening public access to a single address for the few minutes it takes and
   closing it again, sign in as a member of the admin group and run `scripts/bootstrap-db.sql` with the
   identity names and principal ids from the deployment outputs. Usage is in the file header.
4. **Phase 2: workloads.** Deploy again with `deployApps = true` and the image tags.
5. **Migrate.** `az containerapp job start -g <rg> -n <migrationJobName>`, then check the
   execution logs. Repeat for each release that has migrations, before the new API image
   serves traffic (see `0002_build_record` above).
6. **Sign-in.** Add `<webUrl>/auth/callback` as the SPA redirect URI (and `<webUrl>` as a
   post-logout redirect URI) in the identity provider, then open `webUrl`.

The seed is not part of this path; an Azure environment starts empty unless `seedDemoData`
is on.

### Hosted demo

What was actually run on 2026-12-04, in this order. Names end in a suffix the template
derives from the resource group.

1. **Deploy** `main.bicep` with `environmentName=demo`, `deployApps=true`,
   `deployDemoIssuer=true`, `seedDemoData=true`, the three image tags, the Entra
   administrator, `decisionProvider=jev` and two secure values passed from a parameters file
   that was deleted afterwards: `demoUserPasswordHashes` (scrypt hashes produced by
   `python -m dev_issuer.passwords`; the plaintext passwords never left the operator's
   machine) and `jevApiKey`. The first attempt created the foundation and stopped at the
   faults listed below; the registry, database bootstrap and image push were done at that
   point, then the deployment was repeated.
2. **Images**: built locally and pushed with a short-lived registry token
   (`az acr login --expose-token`), tagged with the commit id.
3. **Database roles**: `scripts/bootstrap-db.sql`, run by the Entra administrator (a user,
   not a group) through a single-address firewall rule that was removed, and public access
   disabled again, straight afterwards.
4. **Migrate and create the demo tenants**: `az containerapp job start` on the migration
   job. With `seedDemoData` on it runs `alembic upgrade head` and then
   `python -m insights_api.seed --step tenants` as the schema owner's identity.
5. **Load the demo data**: `az containerapp job start` on the seed job. It runs
   `python -m insights_api.seed --step data` as the API identity, so the data goes through
   row-level security, the privacy gate and the audit trail, with the same model providers
   and Key Vault references as the API.
6. **Test**: the Playwright suite pointed at the public address (see the root README),
   9 passed.
7. **Update the API image.** After the change to what is sent to Jev (root README, "What
   the hosted Jev run found"), the API image was rebuilt, pushed under the new commit id
   and the template deployed again with only `apiImageTag` changed. The API and both jobs
   moved to the new image; web and issuer stayed on theirs.
8. **Reset the demo data**, so the seeded summaries were produced by the new code. One
   execution of the migration job with its arguments overridden for that run only
   (`alembic downgrade base`, then `upgrade head`, then `--step tenants`), then the seed
   job, then a restart of the API revision. This went through the jobs' own identities and
   the private endpoint; no firewall rule was opened. The downgrade-and-upgrade round trip
   was run against a local database first. It destroys every tenant's data, which is the
   point on a demo and never appropriate anywhere else. The Playwright suite passed again
   afterwards (9 passed).

### This version (`9da6a8b`)

Run on 2026-12-05, in this order:

1. **Deploy** the template with the API, web and job images tagged `9da6a8b`. The
   deployment succeeded. It moved the API app and the migration job to the new image
   together; the migration-first order described under
   [Settings added in this version](#settings-added-in-this-version) was not followed.
2. **Reset and migrate**: one execution of the migration job with its arguments overridden
   (`alembic downgrade base`, `upgrade head` to `0002_build_record`, then `--step tenants`).
   Succeeded.
3. **Re-seed**: the seed job. Succeeded. The API revision was then restarted.
4. **Check the stamp**: the hosted web app's `/config.json` reported build `9da6a8b` and
   the demo guide on.
5. **Test**: the Playwright suite (Chromium) against the public address with
   `E2E_ALLOW_MUTATION=1`: 15 passed, 0 skipped (1.9 min). The data-changing specs ran:
   workspace (reset one workspace from the app and restore its demo data), live build,
   samples and the tour. Export, tenant isolation by id, the audit page and the password
   sign-in tests passed too.

### Resetting demo data

There are now two ways, from least to most destructive:

1. **One workspace, from the app.** An admin of a seeded demo workspace opens
   **Workspace**, resets it (typing its short name) and restores the demo data. Only that
   tenant's datasets, profiles and builds are deleted and re-seeded; its audit log is kept
   and records both actions, and the day's decision-call count is unchanged. No Azure access
   is needed. With `decisionProvider = 'jev'`, the restore makes decision calls; they are
   recorded and count towards the day's total. Since `3bfad06`, a
   restore is also refused with 429 before loading anything when its worst case does not fit
   what is left of the day's allowance, and the **Workspace** page warns
   before a reset that could not then be restored until 00:00 UTC; see
   [Restoring the demo data](../README.md#restoring-the-demo-data).
2. **Every tenant, from the jobs** (as in step 8 above). Run the migration job once with
   its arguments overridden for that execution only: downgrade to base, upgrade to head,
   then create the demo tenants. Then start the seed job and restart the API revision. This
   destroys every tenant's data and audit log; use it only on a demo, and try the
   downgrade-and-upgrade round trip on a local database first.

Both have now been run on Azure for this version (`9da6a8b`): the jobs reset in step 2 of
[This version](#this-version-9da6a8b), and the in-app reset and restore by the workspace
browser test in step 5.

Tear it down by deleting the resource group. The vault is purge-protected, so its name
stays reserved while soft-deleted: a later deployment needs a different resource group or
`environmentName`.

## Rough cost drivers

Largest first, at the defaults; check the Azure pricing calculator for your region.

1. **PostgreSQL compute**: one Burstable B1ms instance running all month. Zone-redundant HA
   needs General Purpose and roughly doubles compute (a standby). Storage and backup storage
   beyond the free allowance are billed separately; geo-redundant backup costs more.
2. **Container Apps**: Consumption billing per vCPU-second and GiB-second. With
   `apiMinReplicas = 1` and `webMinReplicas = 1`, two small replicas run all the time; set them
   to 0 to scale to zero, at the cost of cold starts. A hosted demo adds a third always-on
   replica (the sign-in service, 0.25 vCPU).
3. **Private endpoints**: two endpoints, each billed hourly plus per GB processed.
4. **Log Analytics**: per GB ingested; capped at 1 GB/day by default.
5. **Container registry**: Basic SKU daily fee plus storage.
6. **Small items**: Key Vault operations, private DNS zones and queries, outbound data.

## What the first deployment found

Faults that compiling and linting could not see, found on 2026-12-04 and fixed in the
templates or the application:

- **Wrong private DNS zone for Key Vault.** The zone was named after the vault's public
  suffix (`privatelink.vault.azure.net`). The private-link zone is
  `privatelink.vaultcore.azure.net`. With the wrong name the private endpoint's zone group
  wrote no record, the vault name resolved to its closed public address, and the API's Key
  Vault reference failed with "unable to fetch secret". A zone group cannot be pointed at a
  different zone in place; the old group and zone were deleted and the template redeployed.
- **Wrong PostgreSQL server parameter.** `require_secure_connection` does not exist on
  version 17; the parameter is `require_secure_transport`.
- **Azure sign-in needed two packages the image did not have.** `azure-identity` and its
  async transport `aiohttp` are now an `azure` extra, installed in the API image.
- **A fresh environment cannot be seeded in one step.** Creating tenants needs the schema
  owner; loading data must run as the API role so row-level security applies. The seed was
  split into `--step tenants` (migration job) and `--step data` (seed job).
- **The seed job ignored the configured model providers.** It now takes the API's provider
  settings and Key Vault references, so seeded profiles are produced the way the API
  produces them.

Subscription and platform limits met on the way (not template faults):

- West US 3 refused every PostgreSQL flexible server SKU for this subscription
  (`SkuNotAvailable`), although the SKU list reported them; West US 2 accepted B1ms. A
  failed server name stays reserved for a while.
- The subscription allowed one Container Apps environment at a time, counting one still
  being deleted in another region.
- The registry's build service (`az acr build`) could not build these Dockerfiles.
- A new Log Analytics workspace showed almost none of the container logs in the first
  hour; `az containerapp logs show` was used to read them. Whether that was only first-use
  ingestion delay was not followed up.

## What the deployment verified

- **The template deploys** end to end in West US 2 with the hosted-demo options on.
- **Database roles and ownership.** `bootstrap-db.sql` ran on the real server with the real
  `pgaadauth_create_principal_with_oid`; the Entra administrator could revoke `PUBLIC`
  access and grant schema rights as the script assumes. The API role came out as a member
  of `insights_app` with no superuser, `BYPASSRLS`, `CREATEROLE` or `CREATEDB`.
- **Passwordless database sign-in.** The migration job, the seed job and the API each
  connect with their own managed identity (`DB_AUTH_MODE=azure_identity`) through the
  private endpoint; the server's public access is disabled and it has no firewall rules.
  `alembic` starts from the image as the job runs it.
- **Key Vault references over the private endpoint.** With the vault's public access
  disabled, firewall default `Deny` and no trusted-service bypass, Container Apps resolves
  the Jev key for both the API and the seed job, using the API identity and its
  one-secret `Key Vault Secrets User` assignment. The key is written by the deployment
  through Resource Manager and appears nowhere else: the app's secret holds the vault URL,
  and the container reads it as `JEV_API_KEY` through `secretRef`.
- **The web-to-API hop** over the internal address, and the API reading the issuer's key
  set from its public address.
- **The application through its public address.** The Playwright suite passed (9 tests):
  sign-in with passwords, a wrong password refused, the password-less token route absent,
  a profile of one tenant returning 404 to a signed-in user of another, the audit page
  refused to an analyst and its chain verifying for an admin.
- **This version, `9da6a8b`** (2026-12-05): the template deployed with the new tags and
  settings; migration `0002_build_record` applied by the migration job after a downgrade to
  base; the seed job re-seeded the demo tenants; `/config.json` reported build `9da6a8b`
  with the demo guide on; and the Playwright suite passed with data-changing specs allowed,
  15 passed and 0 skipped, including workspace reset and restore, the live build stream
  through ingress and the web proxy, samples, the tour and export.

## What remains unverified

- **Parts of this version on Azure.** `9da6a8b` was deployed and its browser suite passed
  (see [What the deployment verified](#what-the-deployment-verified)), but the daily
  decision-call allowance was not driven to its limit, the migration-before-API order
  above was not followed (the migration ran after the deployment), the live build stream
  was not held open near the ingress or proxy timeouts, and the Jev scores of the re-seeded
  summaries were not inspected. The items observed only on the previous version (database
  roles, Key Vault references) were not re-checked individually.
- **The default path with an external identity provider.** The demo used this repository's
  sign-in service. `oidcIssuer`, `oidcClientId` and the redirect URI step have not been
  exercised against a real provider.
- **An administrator group.** The database was bootstrapped by a user administrator; a
  group is the recommended setup and was not exercised.
- **A two-phase deployment exactly as written** (`deployApps = false`, then `true`) from a
  clean resource group in one pass each. The demo reached the same state through a failed
  first attempt, fixes and repeats. No `what-if` was run.
- **The Anthropic key path.** It is the same mechanism as the Jev key, but only the Jev
  secret was created and resolved.
- **Anything beyond the smallest configuration**: zone-redundant PostgreSQL, storage
  autogrow, more than one replica under load, scaling rules, other regions, sovereign
  clouds (the Key Vault zone name is derived, not observed, there).
- **Operations over time**: secret rotation (a Key Vault reference without a version is
  refreshed by the platform on its own schedule), image updates beyond the single API
  update above, backups and restore, cost against the estimate, and log ingestion after
  the first hour.
- **Defaults chosen conservatively without tuning**: probe timings, replica counts and the
  HTTP concurrency threshold.
- **API versions** are the newest stable versions known to Bicep CLI 0.49.2's type index
  (the linter's `use-recent-api-versions` rule is on). Only the behaviour this one
  deployment touched has been observed.

## Validation

Offline only: it compiles and lints, and contacts no subscription.

```sh
docker run --rm -v "<repo root>:/repo" -w /repo mcr.microsoft.com/azure-cli:latest \
  sh infra/scripts/validate.sh
```

It builds and lints `main.bicep`, every module and `main.bicepparam`, and writes the
generated ARM JSON to stdout, where it is discarded. Nothing is written into the repository.
