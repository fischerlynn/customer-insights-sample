# Azure infrastructure (Bicep)

> **Status: compiled and linted, never deployed.** Nobody has run these templates against an
> Azure subscription: no deployment, no `what-if`, no resources created. They have only been
> built and linted with the Bicep CLI (see [Validation](#validation)). The section
> [What remains unverified](#what-remains-unverified) lists what that leaves open. Treat this
> as a reviewed starting point, not a tested deployment.

This folder describes how the sample could run on Azure Container Apps with managed
identities and Azure Database for PostgreSQL flexible server. The development OIDC issuer in
this repository is **not** part of it: a deployment points at a real identity provider.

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
| `modules/migration-job.bicep` | Manually triggered job: `alembic upgrade head`. |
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
| Private DNS zones | `privatelink.postgres.database.azure.com` and the Key Vault `privatelink` zone, linked to the network. |
| Log Analytics | Container Apps logs. 30 days retention and a 1 GB/day ingestion cap by default. |
| Container registry | Basic SKU, admin user and anonymous pull disabled. |
| Managed identities | `id-insights-api-*`, `id-insights-migrate-*`, `id-insights-web-*`. |
| PostgreSQL flexible server | v17, Burstable `Standard_B1ms`, 32 GiB, 7-day backups by default. Entra-only auth, `require_secure_connection=on`, TLS 1.2 minimum, public access disabled. Database `insights`. Zone-redundant HA opt-in. |
| Key Vault | RBAC authorization, soft delete, purge protection, public access disabled. Secrets only for keys that were supplied. |
| Container Apps environment | Workload profiles (Consumption), VNet-integrated, app-to-app traffic encrypted. |
| `api` app | Internal ingress, port 8000, `/healthz` liveness, `/readyz` readiness, HTTP-concurrency scale rule. |
| `web` app | External HTTPS ingress, port 8080. |
| `migrate` job | Manual trigger, API image, migration identity, no automatic retries. |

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

**Least privilege elsewhere.** AcrPull is scoped to the registry. The template grants no
AcrPush and no data-plane rights to any person: pushing images and reading secrets are
separate, deliberate grants. The registry has no admin user. The vault has purge protection.

## Deployment order

These are the steps a person would follow. **None of them has been run.**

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
   (for example `az acr build`). Whoever pushes needs AcrPush, granted separately.
3. **Bootstrap the database roles.** From a machine that can reach the private endpoint (a
   temporary jump host or a Cloud Shell attached to the network; the server has no public
   access), sign in as a member of the admin group and run `scripts/bootstrap-db.sql` with the
   identity names and principal ids from the deployment outputs. Usage is in the file header.
4. **Phase 2: workloads.** Deploy again with `deployApps = true` and the image tags.
5. **Migrate.** `az containerapp job start -g <rg> -n <migrationJobName>`, then check the
   execution logs. Repeat for each release that has migrations, before or with the new API image.
6. **Sign-in.** Add `<webUrl>/auth/callback` as the SPA redirect URI (and `<webUrl>` as a
   post-logout redirect URI) in the identity provider, then open `webUrl`.

The local seed command is not part of this deployment; an Azure environment starts empty.

## Rough cost drivers

Largest first, at the defaults; check the Azure pricing calculator for your region.

1. **PostgreSQL compute**: one Burstable B1ms instance running all month. Zone-redundant HA
   needs General Purpose and roughly doubles compute (a standby). Storage and backup storage
   beyond the free allowance are billed separately; geo-redundant backup costs more.
2. **Container Apps**: Consumption billing per vCPU-second and GiB-second. With
   `apiMinReplicas = 1` and `webMinReplicas = 1`, two small replicas run all the time; set them
   to 0 to scale to zero, at the cost of cold starts.
3. **Private endpoints**: two endpoints, each billed hourly plus per GB processed.
4. **Log Analytics**: per GB ingested; capped at 1 GB/day by default.
5. **Container registry**: Basic SKU daily fee plus storage.
6. **Small items**: Key Vault operations, private DNS zones and queries, outbound data.

## What remains unverified

Because nothing has been deployed:

- **No deployment, what-if or preflight validation** has run, so Resource Manager-side
  checks (quotas, SKU and zone availability in a region, naming collisions, policy) are
  untested.
- **Database ownership assumption.** `bootstrap-db.sql` assumes the Entra administrator holds
  the privileges of the owner of the Bicep-created `insights` database (it revokes `PUBLIC`
  access and grants `CREATE` on schema `public`). That was exercised only against a local
  PostgreSQL 17 that imitates the Azure privilege model, with a stub for
  `pgaadauth_create_principal_with_oid`. The real function and real ownership are unverified.
- **Key Vault references over a private endpoint.** The vault has public access disabled;
  that Container Apps resolves the references through the vault's private endpoint in this
  topology is unverified. It only matters when a provider key is supplied.
- **The web-to-API hop.** That nginx reaches `http://<api internal FQDN>` with
  `allowInsecure: true` and peer encryption, and that the request is routed to the API, is
  unverified. It depends on nginx sending the upstream host name as `Host`.
- **The application's Azure mode.** `DB_AUTH_MODE=azure_identity` (token acquisition with
  `AZURE_CLIENT_ID`, used as the asyncpg password) and the migration job's use of
  `MIGRATION_DATABASE_URL` belong to the application code. They have not been run against
  Azure, nor has `alembic` been confirmed to start from the image's working directory.
- **Defaults chosen conservatively without confirmation**: storage autogrow is off by default;
  probe timings, replica counts and the HTTP concurrency threshold are untuned guesses.
- **API versions** are the newest stable versions known to Bicep CLI 0.49.2's type index
  (the linter's `use-recent-api-versions` rule is on). Service behaviour behind them hasn't
  been observed.

## Validation

Offline only: it compiles and lints, and contacts no subscription.

```sh
docker run --rm -v "<repo root>:/repo" -w /repo mcr.microsoft.com/azure-cli:latest \
  sh infra/scripts/validate.sh
```

It builds and lints `main.bicep`, every module and `main.bicepparam`, and writes the
generated ARM JSON to stdout, where it is discarded. Nothing is written into the repository.
