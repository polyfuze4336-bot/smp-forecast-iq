# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# routers/demo.py â€” GET /demo/storyline
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

from fastapi import APIRouter

from models.schemas import DemoStep, DemoStorylineResponse

router = APIRouter()


@router.get(
    "/storyline",
    response_model=DemoStorylineResponse,
    summary="Recommended demo click-through storyline",
)
async def get_demo_storyline() -> DemoStorylineResponse:
    """
    Return the structured demo script for a 15-minute client presentation.

    The frontend uses this to drive guided walkthrough mode.
    Each step includes a `ui_action` (what to click/show) and an
    `api_call` (the API call powering that screen).
    """
    steps = [
        DemoStep(
            id="step-1",
            title="The Problem â€” SMP Volatility Hurts SMBs",
            description=(
                "Open with Malaysia NEM SMP data from the past 90 days. "
                "Highlight volatile spikes (e.g., >500 RM/MWh scarcity events). "
                "Explain that SMBs on spot tariffs are fully exposed to these spikes, "
                "while forward-hedged buyers lock in predictable costs. "
                "The gap between smart and uninformed buyers is 15â€“30% of energy spend annually."
            ),
            duration_minutes=2.0,
            highlight=(
                "Malaysian SMBs spending over RM 500k/year on electricity can save "
                "RM 50kâ€“150k annually with better price timing."
            ),
            ui_action="Show SMP historical chart (90-day view) with scarcity event callouts",
            api_call="GET /data/status",
        ),
        DemoStep(
            id="step-2",
            title="Live 1-Day Forecast with Confidence Intervals",
            description=(
                "Request a 1d horizon forecast. Show the 48-point (30-min) series "
                "with the 10â€“90% confidence band. "
                "Point out the on-peak vs off-peak differential. "
                "Highlight the procurement signal (BUY_NOW / HEDGE_50 / WAIT). "
                "Note that the model sees gas prices, demand-supply gap, and time patterns."
            ),
            duration_minutes=3.0,
            highlight=(
                "Model MAE: ~13 RM/MWh on 1d horizon. "
                "Directional accuracy: ~96% â€” useful for timing procurement windows."
            ),
            ui_action="POST /forecast with horizon=1d, model=auto â€” render ForecastChart",
            api_call="POST /forecast  {horizon: '1d', model: 'auto'}",
        ),
        DemoStep(
            id="step-3",
            title="7-Day Planning Horizon for Operations Teams",
            description=(
                "Switch to the 7d horizon (168 hourly points). "
                "Show how weekend demand dips and Monday morning ramps are captured. "
                "Operations teams use this view to schedule energy-intensive processes "
                "(chilling, manufacturing, data centre peak loads) in off-peak windows."
            ),
            duration_minutes=2.0,
            highlight=(
                "Scheduling a 1 MW process shift from peak to off-peak windows "
                "can save RM 4kâ€“12k per month."
            ),
            ui_action="POST /forecast with horizon=7d â€” show weekly pattern view",
            api_call="POST /forecast  {horizon: '7d', model: 'auto'}",
        ),
        DemoStep(
            id="step-4",
            title="30/90-Day Outlook for Finance and Procurement",
            description=(
                "Switch to 30d or 90d horizon. Show daily average SMP trend. "
                "Procurement directors use this to time quarterly hedging contracts. "
                "Explain that longer horizons are driven by seasonal and fuel price patterns "
                "(month_cos, rainfall_proxy, fuel_pressure) rather than intraday noise."
            ),
            duration_minutes=2.0,
            highlight=(
                "90d model captures seasonal SMP uplift in Q2 (Marâ€“May) "
                "due to monsoon-driven hydro output reduction."
            ),
            ui_action="POST /forecast with horizon=30d or 90d",
            api_call="POST /forecast  {horizon: '90d', model: 'auto'}",
        ),
        DemoStep(
            id="step-5",
            title="What-If Scenario: Gas Price Spike + Demand Growth",
            description=(
                "Open the Scenario panel. Apply +15% gas price index and +5% demand growth. "
                "Show how the scenario SMP forecast diverges from base. "
                "Highlight the delta: avg SMP change, number of periods above base, "
                "worst-case peak. "
                "This is the CFO conversation: 'What if gas prices spike in Q3?'"
            ),
            duration_minutes=2.5,
            highlight=(
                "A +15% gas price shock typically pushes Malaysia NEM SMP up "
                "8â€“12% on average, with peaks up 20â€“35% during high-demand periods."
            ),
            ui_action=(
                "POST /forecast/scenario â€” show base vs scenario overlay, delta chart"
            ),
            api_call=(
                "POST /forecast/scenario  {horizon: '1d', gas_price_change_pct: 15, "
                "demand_growth_pct: 5}"
            ),
        ),
        DemoStep(
            id="step-6",
            title="AI-Powered Explanation (Azure OpenAI)",
            description=(
                "Click 'Explain this forecast' on the scenario result. "
                "Show the natural language explanation generated by Azure OpenAI, "
                "grounded exclusively on: forecast output, model metrics, "
                "feature importances, and data status. "
                "No hallucination â€” if data is missing, the model says so. "
                "This is the energy advisor capability that turns data into decisions."
            ),
            duration_minutes=2.0,
            highlight=(
                "Transparent AI: every explanation cites the exact model metrics and "
                "feature importances it used. Auditable, grounded, trustworthy."
            ),
            ui_action="POST /explain â€” show explanation panel with grounding sources",
            api_call=(
                "POST /explain  {forecast_result: {...}, "
                "question: 'Why is SMP higher under the gas price shock scenario?'}"
            ),
        ),
        DemoStep(
            id="step-7",
            title="Model Performance & ROI Close",
            description=(
                "Navigate to the Metrics panel. Show test-set performance: "
                "MAE ~13 RM/MWh (1d), directional accuracy ~96%. "
                "Translate to business value: "
                "a 1 MW facility consuming 720 MWh/month avoids ~RM 9,360/month "
                "in exposure by acting on correct directional signals 96% of the time. "
                "ROI positive within 3 months for facilities using 300 kW+. "
                "Close with deployment options: SaaS API, Power BI plugin, "
                "embedded in ERP/BMS, Azure Marketplace."
            ),
            duration_minutes=1.5,
            highlight=(
                "For a 1 MW SMB customer: estimated annual saving RM 80kâ€“150k. "
                "SMP Forecast IQ licence: RM 1,500â€“5,000/month."
            ),
            ui_action="Navigate to Metrics tab â€” show per-horizon metrics table",
            api_call="GET /metrics",
        ),
    ]

    return DemoStorylineResponse(
        title="SMP Forecast IQ â€” 15-Minute Client Demo",
        audience="Malaysia SMB electricity buyers, CFOs, Operations Directors, Energy Managers",
        total_duration_minutes=sum(s.duration_minutes for s in steps),
        steps=steps,
    )


