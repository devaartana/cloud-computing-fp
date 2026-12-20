#!/usr/bin/env python3
import argparse
import json
import os
import sqlite3
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone


def utcnow():
    return datetime.now(timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s):
    if not s:
        return None
    d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def api_login(base, user, password):
    body = urllib.parse.urlencode({"username": user, "password": password}).encode()
    req = urllib.request.Request(
        base.rstrip("/") + "/auth/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["access_token"]


def api_usage(base, token, since_iso, tenant=None):
    qs = {"since": since_iso}
    if tenant:
        qs["tenant"] = tenant
    url = base.rstrip("/") + "/provider/usage?" + urllib.parse.urlencode(qs)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def meter_report(db_path, since_iso, until_iso, tenant=None):
    if not os.path.exists(db_path):
        return {"lines": [], "metrics": [], "total_cost": 0.0}
    conn = sqlite3.connect(db_path, timeout=10)
    q = (
        "select s.metric, s.label, s.unit, s.tenant, s.vm, s.quantity, s.cost "
        "from sample s join round r on r.id = s.round_id "
        "where r.ts >= ? and r.ts < ?"
    )
    args = [since_iso, until_iso]
    if tenant:
        q += " and s.tenant = ?"
        args.append(tenant)

    lines = {}
    metrics = {}
    for metric, label, unit, t, vm, qty, cost in conn.execute(q, args):
        k = (metric, t, vm)
        ln = lines.setdefault(
            k, {"metric": metric, "label": label, "unit": unit, "tenant": t, "vm": vm, "quantity": 0.0, "cost": 0.0}
        )
        ln["quantity"] += qty
        ln["cost"] += cost

        mt = metrics.setdefault(
            metric, {"metric": metric, "label": label, "unit": unit, "quantity": 0.0, "cost": 0.0}
        )
        mt["quantity"] += qty
        mt["cost"] += cost
    conn.close()

    r4 = lambda d: {**d, "quantity": round(d["quantity"], 4), "cost": round(d["cost"], 4)}
    out_lines = [r4(v) for _, v in sorted(lines.items())]
    out_metrics = [r4(v) for _, v in sorted(metrics.items())]
    return {
        "lines": out_lines,
        "metrics": out_metrics,
        "total_cost": round(sum(v["cost"] for v in lines.values()), 4),
    }


def main():
    default_cfg = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metrics.json"))
    ap = argparse.ArgumentParser(description="Combined three-level cloud usage report (IaaS, CaaS, PaaS/SaaS)")
    ap.add_argument("-c", "--config", default=default_cfg)
    ap.add_argument("--tenant", default="tenant-paas", help="Tenant to report (use 'all' for every tenant)")
    ap.add_argument("--since", help="ISO start timestamp (default: 30 days ago)")
    ap.add_argument("--until", help="ISO end timestamp (default: now)")
    ap.add_argument("--user", default=os.environ.get("VDC_METER_USER", "meter"))
    ap.add_argument("--password", default=os.environ.get("VDC_METER_PASSWORD", ""))
    ap.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = ap.parse_args()

    with open(args.config, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    base_dir = os.path.dirname(os.path.abspath(args.config))
    db_path = cfg.get("db", "state/meter.db")
    if not os.path.isabs(db_path):
        db_path = os.path.join(base_dir, db_path)

    until_dt = parse_time(args.until) or (utcnow() + timedelta(seconds=1))
    since_dt = parse_time(args.since) or (until_dt - timedelta(days=30))
    since_iso, until_iso = iso(since_dt), iso(until_dt)
    tenant = None if args.tenant.lower() == "all" else args.tenant

    if not args.password:
        raise SystemExit("three_level_report.py: provide --password or set VDC_METER_PASSWORD")

    api_url = cfg.get("api") or os.environ.get("VDC_API", "http://127.0.0.1:36100")
    token = api_login(api_url, args.user, args.password)
    iaas_vm = api_usage(api_url, token, since_iso, tenant)
    addon = meter_report(db_path, since_iso, until_iso, tenant)

    by_metric = defaultdict(list)
    for ln in addon["lines"]:
        by_metric[ln["metric"]].append(ln)

    sum_qty = lambda name: round(sum(x["quantity"] for x in by_metric[name]), 4)
    sum_cost = lambda name: round(sum(x["cost"] for x in by_metric[name]), 4)

    summary = {
        "tenant": tenant or "all",
        "since": since_iso,
        "until": until_iso,
        "level1_iaas": {
            "vm_lines": iaas_vm.get("lines", []),
            "total_vm_hours": round(sum(x["vm_hours"] for x in iaas_vm.get("lines", [])), 4),
            "vm_cost": iaas_vm.get("total_cost", 0.0),
            "disk_gb_months": sum_qty("disk"),
            "disk_cost": sum_cost("disk"),
            "internet_hours": sum_qty("internet"),
            "internet_cost": sum_cost("internet"),
            "tunnel_hours": sum_qty("tunnels"),
            "tunnel_cost": sum_cost("tunnels"),
        },
        "level2_caas": {
            "container_hours": by_metric["container-hours"],
            "total_container_hours": sum_qty("container-hours"),
            "container_vcpu": by_metric["container-vcpu"],
            "total_container_vcpu_hours": sum_qty("container-vcpu"),
            "container_vcpu_cost": sum_cost("container-vcpu"),
        },
        "level3_paas_saas": {
            "paas_app_hours": by_metric["paas-app-hours"],
            "total_paas_app_container_hours": sum_qty("paas-app-hours"),
            "paas_app_hours_cost": sum_cost("paas-app-hours"),
            "paas_requests": by_metric["paas-requests"],
            "total_paas_requests": int(round(sum_qty("paas-requests"))),
            "paas_requests_cost": sum_cost("paas-requests"),
            "saas_api_requests": by_metric["saas-api-requests"],
            "total_saas_api_requests": int(round(sum_qty("saas-api-requests"))),
            "saas_api_requests_cost": sum_cost("saas-api-requests"),
            "saas_tasks_created": by_metric["saas-tasks-created"],
            "total_saas_tasks_created": int(round(sum_qty("saas-tasks-created"))),
            "saas_tasks_created_cost": sum_cost("saas-tasks-created"),
        },
        "reconciliation": {
            "level1_container_host_vm_hours": round(
                sum(x["vm_hours"] for x in iaas_vm.get("lines", []) if x["vm"].startswith("ctr-")), 4
            ),
            "level2_caas_container_hours": sum_qty("container-hours"),
            "level3_paas_app_container_hours": sum_qty("paas-app-hours"),
            "container_hours_diff": round(sum_qty("container-hours") - sum_qty("paas-app-hours"), 4),
            "level3_paas_http_requests": int(round(sum_qty("paas-requests"))),
            "level3_saas_customer_api_requests": int(round(sum_qty("saas-api-requests"))),
        },
    }

    if args.json:
        print(json.dumps(summary, indent=2))
        return

    print(f"=== Three-Level Cloud Usage Report (tenant={summary['tenant']}) ===")
    print(f"Period: {since_iso} to {until_iso}\n")

    print("--- Level 1: IaaS (VMs, Container Hosts, Storage, Network) ---")
    for ln in summary["level1_iaas"]["vm_lines"]:
        print(f"  {ln['vm']:18} {ln['flavor']:8} {ln['vm_hours']:8.2f} VM-hr   ${ln['cost']:.4f}")
    print(f"  Subtotal VM-hours: {summary['level1_iaas']['total_vm_hours']:.2f} VM-hr  (${summary['level1_iaas']['vm_cost']:.4f})")
    print(f"  Disk allocated:    {summary['level1_iaas']['disk_gb_months']:.4f} GB-mo  (${summary['level1_iaas']['disk_cost']:.4f})")
    print(f"  Internet access:   {summary['level1_iaas']['internet_hours']:.4f} hr     (${summary['level1_iaas']['internet_cost']:.4f})")
    if summary["level1_iaas"]["tunnel_hours"]:
        print(f"  Public tunnels:    {summary['level1_iaas']['tunnel_hours']:.4f} hr     (${summary['level1_iaas']['tunnel_cost']:.4f})")

    print("\n--- Level 2: CaaS (Containers on Container Hosts) ---")
    for ln in summary["level2_caas"]["container_hours"]:
        print(f"  {ln['vm']:24} {ln['quantity']:8.4f} container-hr")
    print(f"  Total CaaS container-hours: {summary['level2_caas']['total_container_hours']:.4f} container-hr")
    print(f"  Total CaaS container vCPU:  {summary['level2_caas']['total_container_vcpu_hours']:.4f} vCPU-hr  (${summary['level2_caas']['container_vcpu_cost']:.4f})")

    print("\n--- Level 3: PaaS (Apps & Requests) and SaaS (Per-Customer Usage) ---")
    print("  PaaS app container-hours:")
    for ln in summary["level3_paas_saas"]["paas_app_hours"]:
        print(f"    {ln['vm']:22} {ln['quantity']:8.4f} container-hr  (${ln['cost']:.4f})")
    print(f"  Total PaaS app container-hours: {summary['level3_paas_saas']['total_paas_app_container_hours']:.4f} container-hr  (${summary['level3_paas_saas']['paas_app_hours_cost']:.4f})")

    print("  PaaS HTTP requests (via nginx router):")
    for ln in summary["level3_paas_saas"]["paas_requests"]:
        print(f"    {ln['vm']:22} {int(round(ln['quantity'])):8d} requests      (${ln['cost']:.4f})")

    print("  SaaS customer API requests (Taskspace):")
    for ln in summary["level3_paas_saas"]["saas_api_requests"]:
        print(f"    {ln['vm']:22} {int(round(ln['quantity'])):8d} api-requests  (${ln['cost']:.4f})")

    print("  SaaS customer tasks created (Taskspace):")
    for ln in summary["level3_paas_saas"]["saas_tasks_created"]:
        print(f"    {ln['vm']:22} {int(round(ln['quantity'])):8d} tasks         (${ln['cost']:.4f})")

    rec = summary["reconciliation"]
    print("\n--- Three-Level Reconciliation ---")
    print(f"  Level 1 container-host VM-hours:    {rec['level1_container_host_vm_hours']:.4f} VM-hr")
    print(f"  Level 2 CaaS container-hours:       {rec['level2_caas_container_hours']:.4f} container-hr")
    print(f"  Level 3 PaaS app container-hours:   {rec['level3_paas_app_container_hours']:.4f} container-hr")
    print(f"  Difference (L2 CaaS - L3 PaaS):     {rec['container_hours_diff']:.4f} container-hr")
    print(f"  Level 3 PaaS HTTP requests:         {rec['level3_paas_http_requests']} requests")
    print(f"  Level 3 SaaS customer API requests: {rec['level3_saas_customer_api_requests']} api-requests")


if __name__ == "__main__":
    main()
