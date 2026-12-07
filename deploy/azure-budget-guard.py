"""Connect the staging budget to a Logic App that can only deallocate its VM."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

ARM = "https://management.azure.com"
GROUP = "rg-diario-staging"
VM = "vm-diario-staging"
BUDGET = "diario-piloto-5usd"
WORKFLOW = "diario-pause-at-budget"
ACTION_GROUP = "diario-staging-budget"
ROLE = "Diario staging VM deallocation"


def install(az):
    def cli(*args):
        return json.loads(subprocess.check_output([az, *args, "--only-show-errors", "-o", "json"]))

    def rest(method, resource, version, body=None):
        args = ("rest", "--method", method, "--url", f"{ARM}{resource}?api-version={version}")
        if body is None:
            return cli(*args)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as tmp:
            json.dump(body, tmp)
            tmp.flush()
            return cli(*args, "--body", f"@{tmp.name}")

    subscription = cli("account", "show")["id"]
    group = f"/subscriptions/{subscription}/resourceGroups/{GROUP}"
    vm = f"{group}/providers/Microsoft.Compute/virtualMachines/{VM}"
    workflow = f"{group}/providers/Microsoft.Logic/workflows/{WORKFLOW}"
    action_group = f"{group}/providers/Microsoft.Insights/actionGroups/{ACTION_GROUP}"
    budget = f"{group}/providers/Microsoft.Consumption/budgets/{BUDGET}"
    location = cli("vm", "show", "-g", GROUP, "-n", VM)["location"]
    budget_properties = rest("get", budget, "2023-11-01")["properties"]
    if budget_properties["amount"] != 5:
        raise RuntimeError("Expected the staging budget to be USD 5")

    definition = {
        "$schema": "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#",
        "contentVersion": "1.0.0.0",
        "triggers": {"budget_alert": {"type": "Request", "kind": "Http", "inputs": {"schema": {}}}},
        "actions": {"deallocate": {"type": "Http", "inputs": {
            "method": "POST",
            "uri": f"{ARM}{vm}/deallocate?api-version=2024-11-01",
            "authentication": {"type": "ManagedServiceIdentity", "audience": f"{ARM}/"},
        }}},
        "outputs": {},
    }
    principal = rest("put", workflow, "2019-05-01", {
        "location": location, "identity": {"type": "SystemAssigned"},
        "properties": {"state": "Enabled", "definition": definition},
    })["identity"]["principalId"]

    action = "Microsoft.Compute/virtualMachines/deallocate/action"
    roles = cli("role", "definition", "list", "--name", ROLE, "--scope", group)
    if not roles:
        with tempfile.TemporaryDirectory() as folder:
            role_file = Path(folder) / "role.json"
            role_file.write_text(json.dumps({
                "Name": ROLE, "IsCustom": True, "Description": "Deallocate the staging VM.",
                "Actions": [action], "NotActions": [], "AssignableScopes": [group],
            }), encoding="utf-8")
            roles = [cli("role", "definition", "create", "--role-definition", str(role_file))]
    role = roles[0]
    if role["permissions"][0]["actions"] != [action]:
        raise RuntimeError("Unexpected permissions on the staging deallocation role")
    assignments = cli("role", "assignment", "list", "--assignee-object-id", principal,
                      "--scope", vm, "--role", role["id"])
    if not any(item["scope"].lower() == vm.lower() for item in assignments):
        cli("role", "assignment", "create", "--assignee-object-id", principal,
            "--assignee-principal-type", "ServicePrincipal", "--scope", vm, "--role", role["id"])

    trigger = f"{workflow}/triggers/budget_alert/listCallbackUrl"
    callback_url = rest("post", trigger, "2016-06-01")["value"]
    rest("put", action_group, "2023-01-01", {
        "location": "global", "properties": {
            "groupShortName": "diarioStop", "enabled": True,
            "logicAppReceivers": [{
                "name": "Deallocate staging VM", "resourceId": workflow,
                "callbackUrl": callback_url, "useCommonAlertSchema": False,
            }],
        },
    })
    properties = {key: budget_properties[key] for key in (
        "category", "amount", "timeGrain", "timePeriod", "notifications",
    )}
    limit_key = next(key for key in properties["notifications"] if key.lower() == "limitatfive")
    properties["notifications"][limit_key]["contactGroups"] = [action_group]
    result = rest("put", budget, "2023-11-01", {"properties": properties})
    groups = result["properties"]["notifications"][limit_key]["contactGroups"]
    if action_group.lower() not in {item.lower() for item in groups}:
        raise RuntimeError("Azure did not persist the action group on the USD 5 budget")
    print("Azure budget action wired to staging VM deallocation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--az", default="az")
    install(parser.parse_args().az)
