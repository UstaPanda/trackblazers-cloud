# TrackBlazers Cloud

Multi-cloud horse racing registry and racecard CSV analyzer built on **Microsoft Azure** and **Google Cloud**.

- **Demo video:** *(link to be added)*
- **Live app:** `https://trackblazers-cloud-517122.web.app`
- **API:** `https://ca-trackblazers-api.proudsand-18b0b882.eastus2.azurecontainerapps.io`

## Architecture

```mermaid
flowchart LR
    User["Browser"] -->|"HTTPS"| FH["GCP: Firebase Hosting"]
    User -->|"Sign-in (MSAL)"| Entra["Azure: Microsoft Entra ID"]
    User -->|"Analytics"| GA4["Google Analytics 4"]

    FH -->|"REST + Bearer JWT"| ACA["Azure: Container Apps (FastAPI)"]
    ACA -->|"JWKS verification"| Entra
    ACA -->|"Managed Identity"| AKV["Azure: Key Vault"]

    ACA -->|"CSV upload / SAS"| Blob["Azure: Blob Storage (Private)"]
    ACA -->|"Races & reports"| FS["GCP: Cloud Firestore"]

    Blob -->|"Event Grid (BlobCreated)"| Queue["Azure: Storage Queue"]
    Queue -->|"Queue trigger (scale 0->1)"| Func["Azure: Functions on Container Apps (Python)"]
    Func -->|"Key Vault refs"| AKV
    Func -->|"Write report"| FS
```

### Cloud placement

| Component | Provider | Service | Reason |
| :--- | :--- | :--- | :--- |
| Frontend | Google Cloud | Firebase Hosting | Free HTTPS hosting for the Vite/React SPA without needing paid CDN setup. |
| Database | Google Cloud | Cloud Firestore (Native, `us-central1`) | Serverless NoSQL with a free tier (1 GiB, 50k reads / 20k writes daily) and no always-on DB server. |
| Backend API | Microsoft Azure | Container Apps (Consumption, `min_replicas = 0`) | Scales to zero when idle and pulls public `ghcr.io` images without paying for ACR. |
| Auth | Microsoft Azure | Microsoft Entra ID | SPA signs in with MSAL; FastAPI verifies the RS256 Bearer token against Microsoft JWKS. |
| Object storage | Microsoft Azure | Blob Storage (private container `uploads`) | Stores uploaded CSV files privately; downloads use 5-minute User-Delegation SAS URLs. |
| Serverless function | Microsoft Azure | Azure Functions on Container Apps (Python 3.12, `min_replicas = 0`) | Triggered by Azure Event Grid (`Microsoft.Storage.BlobCreated`) via Storage Queue (`racecard-uploads`) with KEDA queue scaling from 0 to 1. Parses racecard stats (overround, implied win probabilities, RPR averages), signs the summary, and writes it to GCP Firestore. |
| Secrets | Microsoft Azure | Key Vault (RBAC + Managed Identity) | Holds the GCP Firestore service account JSON and HMAC signing key; injected via Key Vault references rather than plain app settings. |
| Analytics | Google | Google Analytics 4 | Tracks page views and custom events (`entra_sign_in`, `create_race_entry`, `delete_race_entry`, `upload_race_card`, `download_sas_csv`). |
| IaC | Both | Terraform (`infra/gcp`, `infra/azure`) | Separate stack per cloud with remote state stored in Azure Storage (`azure.tfstate` and `gcp.tfstate`). |
| CI/CD | GitHub Actions | OIDC (Azure Federated Credentials + GCP WIF) | PRs run tests, frontend build, Docker check, and `terraform plan`; merges to `main` deploy both clouds. |

### Cross-cloud flow
1. The SPA hosted on **GCP Firebase Hosting** calls the **Azure Container Apps** API with an Entra ID JWT.
2. The **Azure Container Apps** API reads and writes race documents and analysis records in **GCP Cloud Firestore** using the service account stored in **Azure Key Vault**.
3. Uploading a CSV to private **Azure Blob Storage** fires an **Azure Event Grid (`BlobCreated`)** event into the `racecard-uploads` **Storage Queue**, waking the scale-to-zero **Azure Functions** processor to compute racecard metrics and write the completed report back to **GCP Cloud Firestore**.

## Manual / bootstrap setup

All application resources are created by Terraform (`infra/gcp/` and `infra/azure/`). The following prerequisites are created once before Terraform runs (automated via `scripts/bootstrap_azure.sh`, `scripts/bootstrap_gcp.sh`, and `scripts/sync_bridge_secret.sh`):

1. **Remote state storage (`rg-trackblazers-tfstate` / `tfstate`):** Needs to exist before `terraform init` can connect to `backend "azurerm"`.
2. **GitHub Actions OIDC trust (Azure Federated Credentials + GCP Workload Identity Pool/Provider):** Needed so workflows can run `terraform plan` and `terraform apply` without static cloud keys.
3. **Microsoft Entra ID login app registration:** Created once during Azure bootstrap so the CI/CD OIDC principal does not require directory-wide Microsoft Graph write permissions.
4. **Google Analytics 4 property:** Created in the GA4 dashboard to get the public `G-XXXXXXXXXX` measurement ID.
5. **Budget alert ($5/month on Azure):** Created before deploying infrastructure (GCP project runs on the no-billing Spark tier, so GCP spend is capped at $0).
6. **Bridge secret sync (`scripts/sync_bridge_secret.sh`):** Writes the GCP Firestore service account key directly into Azure Key Vault so the key is never committed to Git or placed in `.tfvars`.

## Deployment

### Local checks
```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pytest -v
cd ../functions/race_card_processor && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pytest -v
cd ../../frontend && npm install && npm run build
```

### Bootstrap and deploy
1. Log in to both CLIs (`az login` or Azure Cloud Shell, and `gcloud auth login`).
2. Run the bootstrap scripts:
   ```bash
   GITHUB_REPO="<owner>/trackblazers-cloud" \
   FRONTEND_URL="https://<hosting-site>.web.app" \
   ALERT_EMAIL="<email>" \
   UNIQUE_SUFFIX="tb01" \
   bash scripts/bootstrap_azure.sh

   GCP_PROJECT_ID="<gcp-project-id>" \
   GITHUB_REPO="<owner>/trackblazers-cloud" \
   bash scripts/bootstrap_gcp.sh
   ```
3. Add the printed non-secret IDs (plus `GA4_MEASUREMENT_ID`) as GitHub Repository Variables under **Settings -> Secrets and variables -> Actions -> Variables**.
4. Open a Pull Request to `main` to verify tests and `terraform plan`, then merge to `main` to deploy both stacks, the Azure Function, and the Firebase Hosting frontend.
5. Sync the Firestore bridge key into Azure Key Vault once:
   ```bash
   GCP_PROJECT_ID="<gcp-project-id>" KEY_VAULT_NAME="kv-trackblazers-tb01" bash scripts/sync_bridge_secret.sh
   ```

### Cleanup
```bash
terraform -chdir=infra/azure destroy
terraform -chdir=infra/gcp destroy
```

## Cost estimate

| Service | Provider | Tier | Estimated cost |
| :--- | :--- | :--- | :--- |
| Firebase Hosting | GCP | Spark free tier | $0.00 |
| Cloud Firestore | GCP | Free tier (1 GiB, 50k R / 20k W daily) | $0.00 |
| Google Analytics 4 | Google | Free | $0.00 |
| Container Apps | Azure | Consumption free grant (`min_replicas = 0`) | $0.00 |
| Azure Functions (Container Apps) | Azure | Consumption free grant (`min_replicas = 0`, KEDA queue) | $0.00 |
| Event Grid + Storage Queue | Azure | 100k free Event Grid ops/mo | $0.00 |
| Blob Storage + TF state | Azure | Standard LRS (<10 MB) | ~$0.01 |
| Key Vault | Azure | Standard ($0.03 / 10k ops) | ~$0.00 |
| Log Analytics | Azure | Free 5 GB/mo | $0.00 |
| **Total** | | **Budget alert: $5** | **<$0.20** |

### Actual cost
*(Screenshots of Azure Cost Management + budget alert and GCP billing status will be added here after deployment.)*

## Author

Solo project by Melih Küçükkurt (`UstaPanda`) — architecture, backend API, Blob-triggered function, React UI, Terraform stacks, and GitHub Actions OIDC pipelines.
