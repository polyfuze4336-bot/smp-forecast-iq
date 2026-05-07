# Architecture — SMP Forecast IQ

**Version:** 2.0  
**Stack:** Microsoft Fabric / ADLS Gen2 · Azure ML · FastAPI · Next.js · Azure OpenAI  
**Region:** Malaysia (Southeast Asia)

---

## 1. End-to-End Data Flow

```
┌─────────────────────────────────────────────────────────────────┐
│  PUBLIC DATA SOURCES                                             │
│                                                                  │
│  Malaysia NEM SMP   Gas Price Index   Coal Benchmark            │
│  (ST / MEDC)        (JKM LNG)         (Newcastle)               │
│                                                                  │
│  Grid Reserve Margin           System Demand                    │
│  (ST outage registry)          (ST half-hourly)                 │
└──────────────────────────┬──────────────────────────────────────┘
                           │
                           ▼  Fabric Data Pipeline / Python ingestion
                           │  (scheduled · validated · retry-on-fail)
                           │
┌──────────────────────────▼──────────────────────────────────────┐
│  FABRIC LAKEHOUSE  or  ADLS Gen2  (Bronze / Silver / Gold)      │
│                                                                  │
│  Bronze: raw ingest      Silver: cleaned, resampled             │
│  Gold:   curated feature table (44 features · 30-min intervals) │
│                                                                  │
│  Data quality gate: completeness · range · staleness checks     │
│  Fallback: synthetic statistical generator if source fails      │
└──────────────────────────┬──────────────────────────────────────┘
                           │
                           ▼  Azure ML Pipeline
                           │
┌──────────────────────────▼──────────────────────────────────────┐
│  AZURE MACHINE LEARNING                                          │
│                                                                  │
│  Training pipeline: Gradient Boosting (XGBoost)                 │
│  Feature engineering: lag features, Fourier, rolling stats      │
│  Experiment tracking: metrics, artifacts, lineage               │
│  Model Registry: versioned model + metadata + approval gate     │
│  Managed Online Endpoint: real-time inference (4 horizons)      │
│  Model Monitor: data drift · accuracy drift · alert rules       │
└──────────────────────────┬──────────────────────────────────────┘
                           │
                           ▼  HTTPS / JSON  (Managed Identity auth)
                           │
┌──────────────────────────▼──────────────────────────────────────┐
│  FASTAPI BACKEND  (Azure App Service · Python 3.11)             │
│                                                                  │
│  /health              /data/status    /metrics                  │
│  /forecast            /forecast/scenario                        │
│  /explain             /ai-explain     /demo/storyline           │
│                                                                  │
│  Azure OpenAI GPT-4o: explanation layer (grounded, no RAG)      │
│  Managed Identity: all Azure resource access · no stored keys   │
│  Azure Key Vault: connection strings · model endpoint URIs      │
└──────────────────────────┬──────────────────────────────────────┘
                           │
                           ▼  HTTPS REST
                           │
┌──────────────────────────▼──────────────────────────────────────┐
│  NEXT.JS 14 FRONTEND  (Azure Static Web Apps · CDN)             │
│                                                                  │
│  /           Landing + KPI cards                                │
│  /cockpit    Data source health                                 │
│  /forecast   SMP chart + procurement signal                     │
│  /drivers    Feature importance analysis                        │
│  /scenario   Scenario simulator (Radix sliders)                 │
│  /analyst    AI Market Analyst (GPT-4o chat)                    │
│  /storyline  Client demo walkthrough                            │
│  /architecture  This diagram                                    │
└──────────────────────────┬──────────────────────────────────────┘
                           │
                           ▼
                    Executive User
```

---

## 2. Security Design

### Managed Identity (Zero Secrets in Code)

All Azure service-to-service calls use **System-Assigned Managed Identity** on the App Service. No connection strings, API keys, or passwords are stored in environment variables or source code.

| Resource accessed | Auth method | Role assigned |
|---|---|---|
| Azure ML Endpoint | Managed Identity | AzureML Data Scientist |
| Azure OpenAI | Managed Identity | Cognitive Services OpenAI User |
| Azure Key Vault | Managed Identity | Key Vault Secrets User |
| ADLS Gen2 / Fabric | Managed Identity | Storage Blob Data Reader |
| Application Insights | Managed Identity | Monitoring Metrics Publisher |

### Azure Key Vault

Secrets that cannot use Managed Identity (external API keys, connection strings for non-Azure sources) are stored in Key Vault and retrieved at runtime via the Managed Identity.

```
App Service (Managed Identity)
  └── GET secretUri → Key Vault
        ├── ST_API_KEY          (Suruhanjaya Tenaga API)
        ├── JKM_API_KEY         (LNG price feed)
        ├── OPENAI_ENDPOINT     (Azure OpenAI resource URI)
        └── ML_ENDPOINT_URI     (Azure ML scoring URI)
```

Key Vault access policy: `get` and `list` only. No write access from application code. Secrets rotated via Key Vault rotation policy.

### Network Security

- App Service: HTTPS-only, TLS 1.2 minimum, HSTS enabled
- Azure ML Endpoint: private endpoint option for production; IP allowlist in POC
- Static Web App: CDN with custom domain + managed certificate
- No inbound ports open other than 443

### Microsoft Entra ID (RBAC)

| Role | Access |
|---|---|
| `SMP-Admin` | Full platform access + model management |
| `SMP-Analyst` | Read forecast + scenario + AI explain |
| `SMP-Viewer` | Dashboard read-only (no scenario, no AI) |

---

## 3. Monitoring Design

### Application Insights

Every FastAPI request is instrumented with Application Insights SDK. Telemetry collected:

- **Requests:** latency, status code, path, dependency calls per request
- **Exceptions:** full stack trace with request context
- **Custom metrics:** model inference latency, Azure OpenAI token usage, mock vs live data ratio
- **Custom events:** `forecast_request`, `scenario_request`, `ai_explain_request`, `fallback_activated`

#### Key Alerts

| Alert | Threshold | Action |
|---|---|---|
| Request failure rate | > 5% over 5 min | Email + Teams webhook |
| P95 latency | > 3 000 ms | Email |
| Forecast endpoint 5xx | Any | PagerDuty (production) |
| ML endpoint unavailable | 2 consecutive failures | Activate fallback mode |

### Log Analytics Workspace

All diagnostics logs from App Service, Azure ML, and Key Vault stream into a shared Log Analytics workspace.

Sample KQL queries:

```kql
-- Forecast endpoint latency trend
requests
| where name contains "/forecast"
| summarize p50=percentile(duration, 50), p95=percentile(duration, 95)
    by bin(timestamp, 5m)
| render timechart

-- Fallback activation events
customEvents
| where name == "fallback_activated"
| extend source = tostring(customDimensions["source"])
| summarize count() by source, bin(timestamp, 1h)

-- Azure OpenAI token spend
customMetrics
| where name == "openai_tokens_used"
| summarize total=sum(value) by bin(timestamp, 1d)
```

### Model Monitoring (Azure ML)

Azure ML Model Monitor runs weekly against a reference dataset (training split):

- **Data drift:** Jensen-Shannon divergence on all 44 input features
- **Prediction drift:** distribution shift on SMP output
- **Data quality:** null rate, out-of-range values, feature schema violations

Alert threshold: JS divergence > 0.1 on any top-10 feature triggers retraining pipeline.

---

## 4. Model Lifecycle

```
Data ingestion (weekly)
        │
        ▼
Feature engineering pipeline
        │
        ▼
Azure ML Training Job
  · XGBoost · 4-horizon multi-output
  · Cross-validation: TimeSeriesSplit (5 folds)
  · Logged metrics: MAE, RMSE, MAPE, directional accuracy
        │
        ▼
Model Registry (versioned)
  · Tags: horizon, training_date, data_end_date, mape
  · Stage: Staging → review → Production
        │
        ▼ (approval gate: MAPE < threshold vs current prod)
        │
        ▼
Managed Online Endpoint (blue/green deployment)
  · New version deployed to staging traffic split (10%)
  · A/B test for 24h
  · Auto-promote if metrics hold; auto-rollback if they degrade
        │
        ▼
Monitoring (data drift weekly → triggers retraining if drift detected)
```

### Model Versioning

| Field | Value |
|---|---|
| Framework | XGBoost 2.x via scikit-learn Pipeline |
| Serialisation | MLflow model format |
| Registry | Azure ML Model Registry |
| Deployment | Managed Online Endpoint (4 vCPU, 8 GB RAM) |
| Fallback | joblib model loaded in-process if endpoint unavailable |

---

## 5. Data Quality Checks

Data quality gates run at every ingestion stage.

### Bronze Layer (Raw Ingest)

| Check | Action on failure |
|---|---|
| Schema validation (column names + types) | Reject file, alert, keep previous |
| Row count > 0 | Reject, alert |
| Timestamp monotonicity | Log warning, attempt repair |
| No all-null columns | Reject, alert |

### Silver Layer (Cleaned)

| Check | Action on failure |
|---|---|
| SMP range: 0–1 800 RM/MWh | Clip with warning, flag row |
| Demand range: 5 000–30 000 MW | Clip with warning |
| Max gap between timestamps < 2h | Interpolate + flag |
| Duplicate timestamps | De-duplicate, keep last |

### Gold Layer (Feature Table)

| Check | Action on failure |
|---|---|
| All 44 features present | Block training, alert |
| No nulls in top-10 features | Impute median, flag |
| Date range covers min 365 days | Block training |
| Feature correlation matrix stable | Log drift warning |

### Data Quality Status API

`GET /data/status` returns per-source quality status, last ingestion time, row count, and any active warnings. The frontend Data Cockpit page renders this in real time.

---

## 6. Fallback Mode

The system degrades gracefully when public data sources are unavailable.

```
Source unreachable?
        │
        ▼ YES
Retry (3x, exponential backoff)
        │
        ▼ Still failing
Use cached last-known-good data (up to 48h stale)
        │
        ▼ Cache expired
Activate SYNTHETIC FALLBACK
  · Statistical generator conditioned on:
    - Historical mean / std per 30-min slot
    - Weekday / weekend seasonality
    - Configurable trend offset
  · Flag all outputs: ingestion_mode = "S" (Synthetic)
        │
        ▼
API responses include: "warnings": ["Gas price feed unavailable — using synthetic fallback"]
Frontend: amber warning badge on Data Cockpit
```

### Fallback Coverage Matrix

| Source | Max stale cache | Synthetic fallback |
|---|---|---|
| Malaysia NEM SMP | 48 hours | ✅ Statistical generator |
| System demand | 24 hours | ✅ Historical pattern + noise |
| Gas price index | 72 hours | ✅ Last value + random walk |
| Coal price | 72 hours | ✅ Last value + random walk |
| Grid reserve margin | 6 hours | ✅ Historical mean |

**DEMO_MODE=true** activates synthetic fallback for all sources simultaneously, enabling fully offline demos.

---

## 7. Well-Architected Framework Alignment

| Pillar | Design decision |
|---|---|
| **Reliability** | Multi-zone App Service · health probes · retry + fallback · circuit breaker on ML endpoint |
| **Security** | Managed Identity throughout · Key Vault · Entra ID RBAC · HTTPS-only · no secrets in code |
| **Cost Optimisation** | Consumption-based Azure ML endpoint · autoscale App Service · CDN caches static assets · Fabric for unified analytics |
| **Performance Efficiency** | In-process joblib fallback under 50 ms · async FastAPI routes · Recharts client-side rendering · CDN edge caching |
| **Operational Excellence** | GitHub Actions CI/CD · App Insights + Log Analytics · model drift monitoring · automated rollback |

---

*Architecture version 2.0 · SMP Forecast IQ · Malaysia NEM · Built with GitHub Copilot + Azure*
