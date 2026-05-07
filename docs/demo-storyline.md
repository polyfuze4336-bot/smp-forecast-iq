# Demo Storyline — SMP Forecast IQ
**Version:** 1.0  
**Audience:** Finance Director, CFO, Procurement Manager, Operations Lead at an SMB energy buyer  
**Duration:** 15 minutes  
**Mode:** Live interactive demo — backend + frontend running, or `DEMO_MODE=true`

---

## 1. Opening

> "Today we will show how Azure can turn public energy market data into a forward-looking SMP forecasting command center."

Malaysia's electricity market — the National Energy Market (NEM) — sets a System Marginal Price (SMP) every 30 minutes. That price determines what large industrial and commercial buyers pay for electricity. It swings from RM 100/MWh at midnight to RM 1,800/MWh during scarcity events. Most SMB energy buyers have no visibility into where it is heading.

This demo shows how a team using GitHub Copilot and Azure built a fully functional AI-powered SMP forecasting platform — from raw public data to executive-ready dashboard — in a matter of weeks.

---

## 2. Business Problem

> "SMP is volatile and affected by demand, generation availability, fuel prices, and generation mix. Manual analysis is slow and difficult to scale."

### Why SMP is Hard to Predict Manually

| Driver | Impact on SMP | Source |
|---|---|---|
| Electricity Demand | High demand → higher SMP | ST / MEDC |
| Gas Price Index (JKM) | Gas at 42% of generation mix | PETRONAS / JKM |
| Coal Benchmark (Newcastle) | Coal at 38% of mix | Newcastle index |
| Reserve Margin | Below 20% → scarcity pricing | ST outage registry |
| Generation Mix | Renewables displace gas | ST metering |
| Time of Day / Season | Peak hour premium 40–60% | Historical NEM |

An analyst tracking all six dimensions in spreadsheets would need hours per day. A machine learning model does it in milliseconds — and can be re-run every 30 minutes as new data arrives.

### The Cost of Getting It Wrong

For a facility consuming 1 MW continuously:
- **Annual electricity spend:** ~RM 1.6 million/year at 184 RM/MWh average
- **Value of 3% optimisation:** ~RM 48,000/year
- **Value of 10% optimisation:** ~RM 160,000/year

Optimisation levers include: shifting flexible load to off-peak hours, timing procurement contracts, and hedging against gas price spikes.

---

## 3. Demo Flow

### Step 1 — Data Cockpit
**What to show:** The platform ingests SMP, demand, supply, generation mix, and fuel cost data from public Malaysia NEM sources. The Data Cockpit displays the health of each data source: last ingested time, row count, data quality status, and whether the feed is live or synthetic.

**What to say:**
> "We pull data from five sources — ST system demand, SMP history, gas index, coal price, and grid reserve margin. Everything is validated before it enters the feature pipeline."

**Key point:** Even with synthetic data in demo mode, the model produces statistically realistic forecasts trained on 6 years of historical NEM data (2018–2024).

**API called:** `GET /data/status`

---

### Step 2 — Forecast Command Center (Day-Ahead)
**What to show:** Select the 1-day horizon and baseline model. The chart shows predicted SMP for the next 48 half-hourly periods with a 95% confidence interval band. The procurement signal badge shows WAIT / HEDGE_50 / BUY_NOW / SPOT_FAVORABLE.

**What to say:**
> "This is your day-ahead signal. The blue line is the point forecast. The shaded band is the 95% confidence interval. The amber dashed line is the 184 RM/MWh long-run average — your reference point."

**Key metric:** 1-day MAE = 13.2 RM/MWh, MAPE = 8.3%, directional accuracy = 74%.

**API called:** `POST /forecast {"horizon": "1d", "model": "baseline"}`

---

### Step 3 — Extend Horizon (30-Day and 90-Day)
**What to show:** Switch to 7-day, then 30-day, then 90-day horizon. Explain that accuracy degrades gracefully but the trend direction remains useful for planning.

**What to say:**
> "Switch to 30 days — now your operations team can plan maintenance windows. Switch to 90 days — your finance team can build an electricity budget. Accuracy is lower at 90 days, but directional accuracy is still 59%, which is better than assuming prices are flat."

**Key comparison:**

| Horizon | MAE | MAPE | Directional Acc. |
|---|---|---|---|
| 1 day | 13.2 RM/MWh | 8.3% | 74% |
| 7 days | 18.4 RM/MWh | 11.1% | 68% |
| 30 days | 24.7 RM/MWh | 14.8% | 63% |
| 90 days | 31.2 RM/MWh | 18.5% | 59% |

**API called:** `POST /forecast {"horizon": "90d", "model": "baseline"}`

---

### Step 4 — Driver Analysis
**What to show:** Navigate to Driver Analysis. Show the horizontal bar chart of feature importances. Point out that gas price index and demand are the top two drivers, together accounting for ~50% of model variance.

**What to say:**
> "The model tells us *why* it made the forecast, not just what the forecast is. Gas price is the single biggest lever — 42% of Malaysia's generation runs on gas. When JKM LNG prices spike, SMP follows within hours."

**Key insight:** Peak hour (08:00–22:00 MYT) vs off-peak is the third most important feature — meaning time-of-use arbitrage is a real, quantifiable opportunity.

**API called:** `POST /forecast {"horizon": "7d"}` → `top_drivers` field

---

### Step 5 — Scenario Simulator
**What to show:** Navigate to Scenario Simulator. Set demand growth to +10% and gas price change to +15%. Run the scenario. Show the base vs scenario overlay chart and the delta cards.

**What to say:**
> "Your procurement team is negotiating a fixed-price contract for Q3. Ask the model: what happens to SMP if gas prices rise 15% and demand grows 10% due to a heatwave? The model shows the combined impact — delta in average SMP, delta in peak vs off-peak, and the procurement signal changes."

**Expected output:** +8–12 RM/MWh average SMP delta, procurement signal shifts toward BUY_NOW.

**API called:** `POST /forecast/scenario {"horizon": "7d", "gas_price_change_pct": 15, "demand_growth_pct": 10}`

---

### Step 6 — AI Market Analyst
**What to show:** Navigate to AI Market Analyst. Click the suggested prompt: *"Why is SMP expected to increase next month?"* Show the Azure OpenAI GPT-4o response, which cites specific feature importances and forecast metrics.

**What to say:**
> "Ask the model in plain English. The AI Analyst is backed by Azure OpenAI GPT-4o, but it can only reference facts from the forecast data — it cannot invent prices, percentages, or market events. Every sentence is grounded."

**Key differentiator:** The LLM prompt is engineered to refuse speculation. If asked about events outside the model's scope, it says so explicitly. This is auditable AI.

**API called:** `POST /ai-explain {"explain_type": "forecast_drivers", "forecast_result": {...}}`

---

### Step 7 — Architecture
**What to show:** Navigate to Architecture. Walk through the five layers: ingestion → storage → ML training → API → frontend. Point out Azure ML, Azure OpenAI, Managed Identity, and Key Vault.

**What to say:**
> "The entire stack runs on Azure. The ML pipeline is reproducible — retrain on new data with one command. The AI explanation layer uses Azure OpenAI with Managed Identity, so there are no API keys in code. GitHub Copilot was used throughout to accelerate development."

**Key points:**
- Azure ML handles training, versioning, and endpoint deployment
- FastAPI backend is containerised and runs on Azure App Service
- Next.js frontend deploys to Azure Static Web Apps
- All secrets in Azure Key Vault — zero hardcoded credentials

---

## 4. Wow Moments

These are the moments that tend to generate the most engagement from executive audiences:

1. **Public data → forecast intelligence** — "You used public data and turned it into something a utility analyst would charge for."
2. **Multiple forecast horizons** — "Day-ahead for operations, 90-day for budgeting — same model, different outputs."
3. **Confidence bands on the chart** — "I've never seen confidence intervals on an energy forecast before."
4. **Natural language explanation** — "So I can just ask it in English? And it explains why?"
5. **Scenario simulation** — "I can test what happens if gas prices spike before signing the contract?"
6. **Reusable Azure ML pipeline** — "If I add a new data feed, does the model retrain automatically?"
7. **Executive-friendly UI** — "This is cleaner than anything our energy broker shows us."
8. **Built with GitHub Copilot + Azure** — "How long did this take to build?"

---

## 5. Production Roadmap

The demo shows a working proof of concept. Here is what a production deployment would add:

| Priority | Item | Value |
|---|---|---|
| 1 | **Official ST / MEDC data feeds** | Replace synthetic data with real-time NEM data |
| 2 | **Weather data integration** | Temperature and humidity improve demand forecast accuracy by ~15% |
| 3 | **Planned outage schedules** | Avoid false scarcity signals from scheduled maintenance |
| 4 | **Richer fuel price feeds** | Real-time JKM LNG and Newcastle coal intraday updates |
| 5 | **MLOps retraining pipeline** | Auto-retrain weekly on new NEM data via Azure ML pipelines |
| 6 | **Power BI reporting** | Export forecast data into existing BI toolchain |
| 7 | **Role-based access control** | Finance sees budget view; procurement sees signal view; ops sees shift schedule |
| 8 | **Model monitoring & drift detection** | Alert when model accuracy degrades; auto-retrain trigger |

### Estimated Timeline to Production

| Phase | Duration | Deliverable |
|---|---|---|
| Data engineering | 3–4 weeks | Live ST/MEDC feed, weather API integration |
| MLOps hardening | 2–3 weeks | Automated retraining, drift monitoring |
| RBAC + security | 1–2 weeks | Entra ID roles, audit logging |
| Power BI connector | 1 week | Scheduled export to Power BI dataset |
| **Total** | **7–10 weeks** | Production-grade deployment |

---

## Pre-Demo Checklist

- [ ] Backend running: `cd backend && uvicorn main:app --reload --port 8000`
- [ ] Frontend running: `cd frontend && npm run dev`
- [ ] `DEMO_MODE=true` in `backend/.env`
- [ ] Browser tabs pre-opened: `localhost:3000`, `localhost:3000/forecast`, `localhost:8000/docs`
- [ ] Screen saver and notifications off
- [ ] Note the current SMP baseline talking point: **RM 184/MWh**

---

*Generated for SMP Forecast IQ — Malaysia NEM · Built with GitHub Copilot + Azure*
