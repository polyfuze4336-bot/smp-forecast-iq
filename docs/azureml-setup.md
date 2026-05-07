# Azure ML Workspace Setup Guide

This guide explains how to connect `ml/train_automl_azureml.py` to an Azure ML workspace so that AutoML time-series forecasting jobs can be submitted for the SMP Forecast IQ demo.

---

## Prerequisites

| Requirement | Min version | Install |
|---|---|---|
| Python | 3.11+ | — |
| Azure CLI | 2.55+ | `winget install Microsoft.AzureCLI` |
| Azure ML SDK v2 | 1.16.0+ | `pip install azure-ai-ml>=1.16.0` |
| azure-identity | 1.16.0+ | `pip install azure-identity>=1.16.0` |

---

## 1. Create the Azure ML Workspace

If you already deployed the full stack with `infra/deploy_azure.sh` or `infra/deploy_azure.ps1`, the workspace was created automatically. Skip to step 3.

### Option A — Azure Portal

1. Go to **portal.azure.com → Create a resource → Azure Machine Learning**
2. Fill in: Subscription, Resource Group (`smp-forecast-iq-rg`), Workspace name (`smp-forecast-ml`), Region (`East Asia` for Malaysia latency)
3. Click **Review + Create**

### Option B — Azure CLI

```bash
az group create --name smp-forecast-iq-rg --location eastasia

az ml workspace create \
  --name smp-forecast-ml \
  --resource-group smp-forecast-iq-rg \
  --location eastasia
```

---

## 2. Install the SDK

```bash
pip install azure-ai-ml>=1.16.0 azure-identity>=1.16.0
```

Verify:

```bash
python -c "import azure.ai.ml; print('SDK OK')"
```

---

## 3. Authenticate

The script uses `DefaultAzureCredential`, which tries these methods in order:

| Method | When it applies |
|---|---|
| **Azure CLI** | Local development (most common) |
| **Managed Identity** | Azure Container Apps / AKS / Azure VMs |
| **Environment variables** | CI/CD pipelines |
| **VS Code credential** | When logged in via VS Code Azure extension |

### Local development (recommended)

```bash
az login
az account set --subscription <your-subscription-id>
```

### Service principal (CI/CD)

```bash
az ad sp create-for-rbac \
  --name smp-forecast-sp \
  --role Contributor \
  --scopes /subscriptions/<subscription-id>/resourceGroups/smp-forecast-iq-rg

# Output includes appId, password, tenant
export AZURE_CLIENT_ID=<appId>
export AZURE_CLIENT_SECRET=<password>
export AZURE_TENANT_ID=<tenant>
```

---

## 4. Set Environment Variables

Copy `.env.azure.example` to `.env.azure` and fill in your values:

```bash
# Required
AZURE_SUBSCRIPTION_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
AZURE_RESOURCE_GROUP=smp-forecast-iq-rg
AZURE_ML_WORKSPACE=smp-forecast-ml

# Optional — override defaults
AZURE_ML_COMPUTE=cpu-cluster-4
AZURE_ML_COMPUTE_SIZE=Standard_DS3_v2
AZURE_REGION=eastasia
```

Load them before running the script:

```bash
# Linux / macOS
set -a && source .env.azure && set +a

# PowerShell (Windows)
Get-Content .env.azure | ForEach-Object {
    if ($_ -match '^\s*([^#][^=]+)=(.*)$') {
        [System.Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), 'Process')
    }
}
```

---

## 5. Verify Configuration

Run a dry-run to check that all settings are valid before submitting real jobs:

```bash
python ml/train_automl_azureml.py --dry-run --verbose
```

Expected output (if configured correctly):

```
[INFO] Connecting to Azure ML workspace: smp-forecast-iq-rg/smp-forecast-ml
[INFO]   Connected: smp-forecast-ml  location=eastasia
[INFO] Compute cluster exists: cpu-cluster-4  (Standard_DS3_v2)
[INFO] [DRY-RUN] would register data asset: smp-forecast-features-1d
[INFO] [DRY-RUN] job config built for horizon 1d — not submitted
...
[INFO] Jobs submitted: 0 / 4   Dry-run mode: True
```

---

## 6. Run AutoML Training

### Submit all four horizons

```bash
python ml/train_automl_azureml.py \
  --experiment smp-forecast-automl \
  --timeout 120
```

This submits four jobs asynchronously. Each job runs for up to 120 minutes. Monitor them in [Azure ML Studio](https://ml.azure.com).

### Submit only short-horizon models

```bash
python ml/train_automl_azureml.py --horizons 1d 7d --timeout 90
```

### Long-horizon jobs (30d, 90d) — use hourly aggregation

At 30-min resolution, 30 days = 1440 periods and 90 days = 4320 periods, which exceeds the Azure ML AutoML recommended maximum of 1000. Aggregate to hourly first:

```bash
python ml/train_automl_azureml.py \
  --horizons 30d 90d \
  --aggregate-hourly \
  --timeout 180
```

### Submit, wait, and register models in one command

```bash
python ml/train_automl_azureml.py \
  --horizons 1d 7d \
  --timeout 90 \
  --register \
  --wait
```

---

## 7. Compute Cluster Notes

The script automatically creates a `cpu-cluster-4` cluster with `min_instances=0` (scale-to-zero) if it does not already exist. You will only be billed while jobs are running.

For faster AutoML trials, use a memory-optimized SKU:

```bash
python ml/train_automl_azureml.py \
  --vm-size Standard_E4s_v3
```

| SKU | vCPUs | RAM | Approximate cost (East Asia) |
|---|---|---|---|
| Standard_DS3_v2 | 4 | 14 GB | ~$0.25/hr per node |
| Standard_DS4_v2 | 8 | 28 GB | ~$0.50/hr per node |
| Standard_E4s_v3 | 4 | 32 GB | ~$0.35/hr per node |

With `max_instances=4` and `timeout=120`, the maximum cost per horizon is approximately **$2–4**.

---

## 8. Artifacts

After submission, a report is written to `ml/artifacts/azureml_submission_report.json` with job names and Studio URLs for each horizon.

After model registration (`--register`), models appear in **Azure ML Studio → Models** as:

- `smp-forecast-automl-1d`
- `smp-forecast-automl-7d`
- `smp-forecast-automl-30d`
- `smp-forecast-automl-90d`

These can be deployed to a managed online endpoint using `ml/deploy_model_endpoint.py`.

---

## 9. No Azure ML? Local Fallback

If Azure ML is not configured (missing env vars or SDK not installed), the script automatically falls back to `train_baseline_model.py`, which produces equivalent local artifacts using RandomForestRegressor.

To force local mode explicitly:

```bash
python ml/train_automl_azureml.py --force-local
```

---

## 10. Troubleshooting

| Error | Cause | Fix |
|---|---|---|
| `AZURE_SUBSCRIPTION_ID not set` | Missing env var | Export the variable (section 4) |
| `ClientAuthenticationError` | Not logged in | `az login` |
| `ResourceNotFoundError: workspace` | Wrong workspace name | Check `AZURE_ML_WORKSPACE` |
| `QuotaExceeded` | Insufficient core quota | Request quota increase in portal |
| `MLTable format error` | Parquet timestamp format | Run `ml/feature_engineering.py` to regenerate |
| `forecast_horizon > 1000` warning | Long horizon at 30-min | Add `--aggregate-hourly` flag |
| Job stuck at `Queued` | Cold cluster start | Wait 3–5 min for node provisioning |

### Check workspace connectivity manually

```python
from azure.ai.ml import MLClient
from azure.identity import DefaultAzureCredential
import os

client = MLClient(
    credential=DefaultAzureCredential(),
    subscription_id=os.environ["AZURE_SUBSCRIPTION_ID"],
    resource_group_name=os.environ["AZURE_RESOURCE_GROUP"],
    workspace_name=os.environ["AZURE_ML_WORKSPACE"],
)
ws = client.workspaces.get(os.environ["AZURE_ML_WORKSPACE"])
print(f"Connected: {ws.name}  location={ws.location}")
```
