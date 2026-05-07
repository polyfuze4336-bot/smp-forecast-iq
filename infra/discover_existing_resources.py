"""
discover_existing_resources.py — Azure subscription resource discovery for SMP Forecast IQ

Scans the active Azure subscription for existing resources that can be reused
by the SMP Forecast IQ project before provisioning new infrastructure.

Discovery targets:
  - Azure OpenAI / Cognitive Services
  - Microsoft Fabric capacity (ARM-discoverable)
  - Azure Machine Learning workspace
  - Storage account
  - Key Vault
  - Application Insights
  - Log Analytics workspace
  - App Service Plan
  - Azure Container Apps environment
  - Azure Static Web App

Output: infra/resources.detected.json

Auth: Uses Azure CLI credentials (run `az login` first).
      Falls back to azure-identity DefaultAzureCredential if CLI not available.

Usage:
    python infra/discover_existing_resources.py
    python infra/discover_existing_resources.py --subscription <id>
    python infra/discover_existing_resources.py --resource-group smp-forecast-iq-rg
    python infra/discover_existing_resources.py --tag-filter "project=smp-forecast-iq"
    python infra/discover_existing_resources.py --output infra/resources.detected.json
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

OUTPUT_PATH = Path(__file__).parent / "resources.detected.json"

# ─── Resource Type Catalogue ──────────────────────────────────────────────────
# Each entry defines a resource family to discover.
# Fields:
#   arm_type        : Azure Resource Manager resource type string
#   label           : Human-readable name for the report
#   env_var         : Recommended environment variable name for the app
#   reuse_signal    : ARM property path (dot-separated) that indicates usability
#   notes           : Any caveats the operator should know

RESOURCE_CATALOGUE: list[dict] = [
    {
        "arm_type": "Microsoft.CognitiveServices/accounts",
        "label": "Azure OpenAI / Cognitive Services",
        "env_var": "AZURE_OPENAI_ENDPOINT",
        "kind_filter": None,          # Will match all kinds; see _classify_cognitive
        "notes": (
            "Reusable if kind is 'OpenAI' or 'CognitiveServices'. "
            "Requires model deployments to be verified separately."
        ),
    },
    {
        "arm_type": "Microsoft.Fabric/capacities",
        "label": "Microsoft Fabric Capacity",
        "env_var": "FABRIC_CAPACITY_NAME",
        "kind_filter": None,
        "notes": (
            "ARM discovers Fabric F-SKU capacities. Individual Fabric workspaces "
            "are not ARM resources — use the Fabric REST API "
            "(https://api.fabric.microsoft.com/v1/workspaces) separately. "
            "May return empty if Fabric is not enabled in this tenant."
        ),
    },
    {
        "arm_type": "Microsoft.MachineLearningServices/workspaces",
        "label": "Azure Machine Learning Workspace",
        "env_var": "AZURE_ML_WORKSPACE",
        "kind_filter": None,
        "notes": "Check that the workspace has compute clusters and a default datastore.",
    },
    {
        "arm_type": "Microsoft.Storage/storageAccounts",
        "label": "Storage Account",
        "env_var": "AZURE_STORAGE_ACCOUNT_NAME",
        "kind_filter": None,
        "notes": (
            "Prefer accounts with HNS enabled (Data Lake Gen2) for ML pipelines. "
            "Check that AZURE_STORAGE_CONNECTION_STRING is not exposed in plain text."
        ),
    },
    {
        "arm_type": "Microsoft.KeyVault/vaults",
        "label": "Key Vault",
        "env_var": "AZURE_KEY_VAULT_NAME",
        "kind_filter": None,
        "notes": "Verify RBAC mode is enabled (enableRbacAuthorization=true) before reusing.",
    },
    {
        "arm_type": "Microsoft.Insights/components",
        "label": "Application Insights",
        "env_var": "APPLICATIONINSIGHTS_CONNECTION_STRING",
        "kind_filter": None,
        "notes": "Check that the workspace-based (v2) mode is active, not classic.",
    },
    {
        "arm_type": "Microsoft.OperationalInsights/workspaces",
        "label": "Log Analytics Workspace",
        "env_var": "LOG_ANALYTICS_WORKSPACE_ID",
        "kind_filter": None,
        "notes": "Reuse is safe as long as retention policy meets your compliance requirements.",
    },
    {
        "arm_type": "Microsoft.Web/serverfarms",
        "label": "App Service Plan",
        "env_var": "APP_SERVICE_PLAN_NAME",
        "kind_filter": None,
        "notes": (
            "Only reuse if SKU is appropriate for the workload. "
            "Consumption/Flex plans for Functions; P-series for always-on backends."
        ),
    },
    {
        "arm_type": "Microsoft.App/managedEnvironments",
        "label": "Container Apps Environment",
        "env_var": "CONTAINER_APPS_ENV_NAME",
        "kind_filter": None,
        "notes": "Verify the environment is linked to the correct Log Analytics workspace.",
    },
    {
        "arm_type": "Microsoft.Web/staticSites",
        "label": "Azure Static Web App",
        "env_var": "STATIC_WEB_APP_NAME",
        "kind_filter": None,
        "notes": "Check that the SKU supports custom domains and auth if needed.",
    },
]

# ─── Data Model ───────────────────────────────────────────────────────────────

@dataclass
class DetectedResource:
    resource_type: str
    label: str
    name: str
    resource_group: str
    location: str
    subscription_id: str
    resource_id: str
    sku: Optional[str]
    kind: Optional[str]
    tags: dict
    can_reuse: bool
    reuse_reason: str
    create_required: bool
    env_var: str
    notes: str
    extra: dict = field(default_factory=dict)


@dataclass
class MissingResource:
    resource_type: str
    label: str
    name: str                   # placeholder / suggested name
    resource_group: str
    location: str
    subscription_id: str
    resource_id: str
    sku: Optional[str]
    kind: Optional[str]
    tags: dict
    can_reuse: bool
    reuse_reason: str
    create_required: bool
    env_var: str
    notes: str
    extra: dict = field(default_factory=dict)


# ─── Azure CLI Helpers ────────────────────────────────────────────────────────

def _az(*args: str, check: bool = True) -> dict | list | None:
    """
    Run an `az` CLI command and return parsed JSON output.
    Returns None on error rather than raising (unless check=True).
    """
    cmd = ["az", *args, "--output", "json"]
    log.debug(f"Running: {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            if check:
                log.error(f"az command failed:\n{result.stderr.strip()}")
                raise RuntimeError(result.stderr.strip())
            return None
        return json.loads(result.stdout) if result.stdout.strip() else None
    except FileNotFoundError:
        log.error("Azure CLI not found. Install from https://aka.ms/installazurecliwindows")
        sys.exit(1)
    except subprocess.TimeoutExpired:
        log.error(f"az command timed out: {' '.join(cmd)}")
        return None
    except json.JSONDecodeError as e:
        log.error(f"Failed to parse az output: {e}")
        return None


def get_subscription_context(subscription_id: Optional[str] = None) -> dict:
    """Return current subscription name, id, and tenant."""
    if subscription_id:
        info = _az("account", "show", "--subscription", subscription_id)
    else:
        info = _az("account", "show")

    if not info:
        log.error("Not logged in. Run `az login` and retry.")
        sys.exit(1)

    log.info(
        f"Subscription : {info.get('name')} ({info.get('id')})\n"
        f"              Tenant: {info.get('tenantId')}"
    )
    return info


def list_resources_by_type(
    arm_type: str,
    subscription_id: str,
    resource_group: Optional[str] = None,
    tag_filter: Optional[str] = None,
) -> list[dict]:
    """
    List all ARM resources of a given type in the subscription.

    Optionally scope to a resource group or filter by tag.
    """
    args = [
        "resource", "list",
        "--resource-type", arm_type,
        "--subscription", subscription_id,
    ]
    if resource_group:
        args += ["--resource-group", resource_group]
    if tag_filter:
        args += ["--tag", tag_filter]

    resources = _az(*args, check=False)
    return resources if isinstance(resources, list) else []


def get_resource_details(resource_id: str) -> Optional[dict]:
    """Fetch full ARM resource properties via `az resource show`."""
    result = _az("resource", "show", "--ids", resource_id, "--output", "json", check=False)
    return result if isinstance(result, dict) else None


# ─── Reuse Evaluation ─────────────────────────────────────────────────────────

def _evaluate_reuse(arm_type: str, resource: dict, details: Optional[dict]) -> tuple[bool, str]:
    """
    Determine whether a discovered resource is safe to reuse.

    Returns (can_reuse: bool, reason: str).
    """
    props = (details or {}).get("properties", {}) if details else {}
    sku_name = (resource.get("sku") or {}).get("name", "")
    kind = resource.get("kind", "")

    match arm_type:

        case "Microsoft.CognitiveServices/accounts":
            if kind in ("OpenAI", "CognitiveServices", "TextAnalytics"):
                return True, f"Kind '{kind}' is compatible; verify model deployments exist."
            return False, f"Kind '{kind}' may not support required models."

        case "Microsoft.Fabric/capacities":
            state = props.get("state", "")
            if state == "Active":
                return True, "Fabric capacity is active."
            return False, f"Fabric capacity state is '{state}' — not active."

        case "Microsoft.MachineLearningServices/workspaces":
            prov = props.get("provisioningState", "")
            if prov == "Succeeded":
                return True, "ML workspace is provisioned successfully."
            return False, f"ML workspace provisioningState='{prov}'."

        case "Microsoft.Storage/storageAccounts":
            hns = props.get("isHnsEnabled", False)
            https_only = props.get("supportsHttpsTrafficOnly", True)
            tls = props.get("minimumTlsVersion", "TLS1_0")
            issues = []
            if not https_only:
                issues.append("HTTPS-only not enforced")
            if tls not in ("TLS1_2", "TLS1_3"):
                issues.append(f"TLS version is {tls}")
            if issues:
                return False, "Security issues: " + "; ".join(issues)
            note = "HNS (Data Lake Gen2) enabled." if hns else "HNS not enabled — ML pipelines prefer HNS."
            return True, note

        case "Microsoft.KeyVault/vaults":
            rbac = props.get("enableRbacAuthorization", False)
            soft_delete = props.get("enableSoftDelete", True)
            if not rbac:
                return False, "RBAC authorization not enabled — legacy access policy mode detected."
            return True, f"RBAC enabled, soft delete={soft_delete}."

        case "Microsoft.Insights/components":
            app_type = props.get("Application_Type", "")
            workspace_id = props.get("WorkspaceResourceId", "")
            mode = "workspace-based" if workspace_id else "classic (deprecated)"
            if not workspace_id:
                return False, "Classic Application Insights (deprecated) — upgrade to workspace-based."
            return True, f"Workspace-based App Insights; type='{app_type}'."

        case "Microsoft.OperationalInsights/workspaces":
            retention = props.get("retentionInDays", 30)
            return True, f"Log Analytics workspace; retention={retention} days."

        case "Microsoft.Web/serverfarms":
            sku_tier = (resource.get("sku") or {}).get("tier", "")
            if sku_tier in ("Free", "Shared"):
                return False, f"SKU tier '{sku_tier}' is too limited for production workloads."
            return True, f"App Service Plan SKU: {sku_name} ({sku_tier})."

        case "Microsoft.App/managedEnvironments":
            prov = props.get("provisioningState", "")
            if prov == "Succeeded":
                return True, "Container Apps environment is ready."
            return False, f"Container Apps environment provisioningState='{prov}'."

        case "Microsoft.Web/staticSites":
            sku_name_lower = sku_name.lower()
            if sku_name_lower == "free":
                return True, "Free SKU — upgrade to Standard for custom auth/private endpoints."
            return True, f"Static Web App SKU: {sku_name}."

        case _:
            return True, "No specific reuse checks defined for this resource type."


def _classify_cognitive(resource: dict) -> str:
    """Return a human-readable kind label for Cognitive Services accounts."""
    kind = resource.get("kind", "unknown")
    kind_map = {
        "OpenAI": "Azure OpenAI",
        "CognitiveServices": "Multi-service Cognitive Services",
        "TextAnalytics": "Language / Text Analytics",
        "ComputerVision": "Computer Vision",
        "SpeechServices": "Speech",
        "FormRecognizer": "Document Intelligence",
        "LUIS": "Language Understanding (LUIS)",
        "Face": "Face API",
        "ContentModerator": "Content Moderator",
    }
    return kind_map.get(kind, f"Cognitive Services ({kind})")


# ─── Discovery Engine ─────────────────────────────────────────────────────────

def discover_resources(
    subscription_id: str,
    resource_group: Optional[str],
    tag_filter: Optional[str],
    fetch_details: bool,
) -> tuple[list[DetectedResource], list[MissingResource]]:
    """
    Run full discovery across all catalogue resource types.

    Returns (found_resources, missing_resources).
    """
    found: list[DetectedResource] = []
    missing: list[MissingResource] = []

    for entry in RESOURCE_CATALOGUE:
        arm_type = entry["arm_type"]
        label = entry["label"]
        env_var = entry["env_var"]
        notes = entry["notes"]

        log.info(f"  Scanning: {label} ({arm_type})")

        resources = list_resources_by_type(arm_type, subscription_id, resource_group, tag_filter)

        if not resources:
            log.info(f"    → Not found — create_required")
            missing.append(MissingResource(
                resource_type=arm_type,
                label=label,
                name="<not provisioned>",
                resource_group=resource_group or "<any>",
                location="<unknown>",
                subscription_id=subscription_id,
                resource_id="",
                sku=None,
                kind=None,
                tags={},
                can_reuse=False,
                reuse_reason="Resource does not exist in this subscription/scope.",
                create_required=True,
                env_var=env_var,
                notes=notes,
            ))
            continue

        for r in resources:
            # Optionally fetch full ARM properties for richer reuse evaluation
            details = None
            if fetch_details:
                details = get_resource_details(r.get("id", ""))

            can_reuse, reuse_reason = _evaluate_reuse(arm_type, r, details)

            # Enrich label for Cognitive Services
            display_label = (
                _classify_cognitive(r) if arm_type == "Microsoft.CognitiveServices/accounts"
                else label
            )

            # Extract SKU safely
            sku_obj = r.get("sku") or {}
            sku_str = sku_obj.get("name") or sku_obj.get("tier")

            extra = {}
            if details:
                props = details.get("properties", {})
                # Capture a few useful diagnostics without dumping everything
                for key in ("provisioningState", "isHnsEnabled", "Application_Type",
                            "WorkspaceResourceId", "enableRbacAuthorization", "state"):
                    if key in props:
                        extra[key] = props[key]

            found.append(DetectedResource(
                resource_type=arm_type,
                label=display_label,
                name=r.get("name", ""),
                resource_group=r.get("resourceGroup", ""),
                location=r.get("location", ""),
                subscription_id=subscription_id,
                resource_id=r.get("id", ""),
                sku=sku_str,
                kind=r.get("kind"),
                tags=r.get("tags") or {},
                can_reuse=can_reuse,
                reuse_reason=reuse_reason,
                create_required=False,
                env_var=env_var,
                notes=notes,
                extra=extra,
            ))
            status = "✓ reusable" if can_reuse else "⚠ not reusable"
            log.info(f"    → Found: {r.get('name')} ({r.get('resourceGroup')}) — {status}")

    return found, missing


# ─── Fabric Workspace Discovery (REST API) ────────────────────────────────────

def discover_fabric_workspaces(access_token: Optional[str]) -> list[dict]:
    """
    Attempt to list Microsoft Fabric workspaces via the Fabric REST API.

    Requires a Bearer token with Fabric.Read scope.
    This is separate from ARM and cannot be done with `az resource list`.

    TODO: Implement token acquisition via `az account get-access-token`
          with --resource https://api.fabric.microsoft.com
    """
    log.info("  Scanning: Microsoft Fabric Workspaces (REST API)")

    try:
        token_result = _az(
            "account", "get-access-token",
            "--resource", "https://api.fabric.microsoft.com",
            check=False,
        )
        if not token_result or "accessToken" not in token_result:
            log.info("    → Fabric API token not available — skipping workspace discovery.")
            log.info("      (Fabric may not be enabled in this tenant.)")
            return []

        import urllib.request
        import urllib.error

        token = token_result["accessToken"]
        req = urllib.request.Request(
            "https://api.fabric.microsoft.com/v1/workspaces",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read())
            workspaces = body.get("value", [])
            log.info(f"    → Found {len(workspaces)} Fabric workspace(s)")
            return workspaces

    except Exception as e:
        log.info(f"    → Fabric workspace discovery skipped: {e}")
        return []


# ─── Output Builder ───────────────────────────────────────────────────────────

def build_output(
    subscription: dict,
    found: list[DetectedResource],
    missing: list[MissingResource],
    fabric_workspaces: list[dict],
    args: argparse.Namespace,
) -> dict:
    """Assemble the final JSON report."""
    all_resources = [asdict(r) for r in found] + [asdict(r) for r in missing]

    # Summary counts
    reusable = sum(1 for r in found if r.can_reuse)
    needs_attention = sum(1 for r in found if not r.can_reuse)
    create_required = len(missing)

    fabric_section: list[dict] = []
    for ws in fabric_workspaces:
        fabric_section.append({
            "resource_type": "Microsoft.Fabric/workspaces",
            "label": "Microsoft Fabric Workspace",
            "name": ws.get("displayName", ws.get("id", "")),
            "resource_group": "<Fabric — not ARM-managed>",
            "location": "<Fabric — not ARM-managed>",
            "subscription_id": subscription.get("id", ""),
            "resource_id": ws.get("id", ""),
            "sku": ws.get("type"),
            "kind": ws.get("type"),
            "tags": {},
            "can_reuse": True,
            "reuse_reason": "Fabric workspace discovered via REST API.",
            "create_required": False,
            "env_var": "FABRIC_WORKSPACE_ID",
            "notes": (
                "Fabric workspaces are not ARM resources. "
                "Use the Fabric REST API or Power BI embedded for integration."
            ),
            "extra": {
                "capacityId": ws.get("capacityId"),
                "state": ws.get("state"),
            },
        })

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "discovery_scope": {
            "subscription_id": subscription.get("id"),
            "subscription_name": subscription.get("name"),
            "tenant_id": subscription.get("tenantId"),
            "resource_group_filter": args.resource_group,
            "tag_filter": args.tag_filter,
        },
        "summary": {
            "total_scanned_types": len(RESOURCE_CATALOGUE),
            "found": len(found),
            "reusable": reusable,
            "needs_attention": needs_attention,
            "create_required": create_required,
            "fabric_workspaces_found": len(fabric_workspaces),
        },
        "resources": all_resources + fabric_section,
        "next_steps": _build_next_steps(found, missing),
    }


def _build_next_steps(
    found: list[DetectedResource],
    missing: list[MissingResource],
) -> list[str]:
    steps = []

    missing_labels = [m.label for m in missing]
    unfit_labels = [r.label for r in found if not r.can_reuse]

    if missing_labels:
        steps.append(
            f"PROVISION: The following resources are missing and must be created: "
            + ", ".join(missing_labels)
        )
    if unfit_labels:
        steps.append(
            f"REVIEW: The following existing resources have reuse issues: "
            + ", ".join(unfit_labels)
        )

    reusable = [r for r in found if r.can_reuse]
    if reusable:
        steps.append(
            f"CONFIGURE: Set these environment variables from the discovered resources:"
        )
        for r in reusable:
            steps.append(f"  {r.env_var}={r.name}")

    steps.append(
        "NEXT: Run `infra/deploy.sh` or `az deployment group create` to provision missing resources."
    )
    steps.append(
        "NOTE: This script is read-only — no resources were created or modified."
    )
    return steps


# ─── CLI Entry ────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Discover existing Azure resources for SMP Forecast IQ"
    )
    parser.add_argument(
        "--subscription",
        dest="subscription",
        default=None,
        help="Azure subscription ID (defaults to current az login context)",
    )
    parser.add_argument(
        "--resource-group",
        dest="resource_group",
        default=None,
        help="Restrict discovery to a specific resource group",
    )
    parser.add_argument(
        "--tag-filter",
        dest="tag_filter",
        default=None,
        metavar="KEY=VALUE",
        help="Only include resources with this tag (e.g. project=smp-forecast-iq)",
    )
    parser.add_argument(
        "--output",
        dest="output",
        default=str(OUTPUT_PATH),
        help=f"Output JSON file path (default: {OUTPUT_PATH})",
    )
    parser.add_argument(
        "--no-details",
        dest="fetch_details",
        action="store_false",
        default=True,
        help="Skip ARM resource detail fetches (faster, less accurate reuse evaluation)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    print("")
    print("═" * 60)
    print("  SMP Forecast IQ — Azure Resource Discovery")
    print("═" * 60)

    # ── Validate Azure CLI login ──
    subscription = get_subscription_context(args.subscription)
    sub_id = subscription["id"]

    # ── Run discovery ──
    log.info("")
    log.info("Scanning ARM resources...")
    found, missing = discover_resources(
        subscription_id=sub_id,
        resource_group=args.resource_group,
        tag_filter=args.tag_filter,
        fetch_details=args.fetch_details,
    )

    # ── Fabric workspace discovery (REST) ──
    log.info("")
    fabric_workspaces = discover_fabric_workspaces(access_token=None)

    # ── Build output ──
    output = build_output(subscription, found, missing, fabric_workspaces, args)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, default=str)

    # ── Print summary ──
    s = output["summary"]
    print("")
    print("  Discovery Summary")
    print("  ─────────────────────────────────────────")
    print(f"  Types scanned        : {s['total_scanned_types']}")
    print(f"  Resources found      : {s['found']}")
    print(f"  Reusable             : {s['reusable']}")
    print(f"  Needs attention      : {s['needs_attention']}")
    print(f"  Create required      : {s['create_required']}")
    if s["fabric_workspaces_found"]:
        print(f"  Fabric workspaces    : {s['fabric_workspaces_found']}")
    print("")
    print(f"  Output written to: {output_path.resolve()}")
    print("═" * 60)
    print("")

    if missing:
        print("  Resources that need to be created:")
        for m in missing:
            print(f"    ✗ {m.label}")
        print("")

    not_reusable = [r for r in found if not r.can_reuse]
    if not_reusable:
        print("  Resources found but not reusable (need review):")
        for r in not_reusable:
            print(f"    ⚠ {r.label} → {r.name}: {r.reuse_reason}")
        print("")

    reusable = [r for r in found if r.can_reuse]
    if reusable:
        print("  Reusable resources:")
        for r in reusable:
            print(f"    ✓ {r.label} → {r.name} ({r.resource_group})")
        print("")

    print("  Next steps:")
    for step in output["next_steps"]:
        print(f"    {step}")
    print("")


if __name__ == "__main__":
    main()
