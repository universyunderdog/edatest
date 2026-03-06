#!/usr/bin/env python3
import argparse
import json
from pathlib import Path


TWO_PIN_TYPES = {"resistor", "capacitor", "inductor", "led", "switch_2pin"}
THREE_PIN_TYPES = {"bjt_npn", "bjt_pnp", "mos_n", "mos_p"}


def load_json(path):
    with Path(path).open("r", encoding="utf-8") as f:
        return json.load(f)


def validate_resolved_plan(resolved: dict, catalog: dict):
    errors = []
    warnings = []

    components = resolved.get("components", [])
    nets = resolved.get("nets", [])
    catalog_types = catalog.get("types", {})

    comp_by_ref = {c["ref"]: c for c in components}
    pin_usage = {}

    for c in components:
        ref = c["ref"]
        ctype = c.get("type", "")
        if ctype not in catalog_types:
            warnings.append(f"{ref}: type '{ctype}' not found in catalog (likely placeholder flow).")

    for net in nets:
        net_name = net.get("name", "")
        connections = net.get("connections", [])
        if len(connections) < 2:
            warnings.append(f"net '{net_name}': less than 2 connections.")
        for conn in connections:
            ref = conn.get("ref", "")
            pin = str(conn.get("pin", ""))
            comp = comp_by_ref.get(ref)
            if not comp:
                errors.append(f"net '{net_name}': component '{ref}' does not exist.")
                continue
            ctype = comp.get("type", "")
            entry = catalog_types.get(ctype, {})
            valid_pins = {str(p) for p in entry.get("pins", [])}
            if valid_pins and pin not in valid_pins:
                errors.append(f"net '{net_name}': {ref}.{pin} is invalid for type '{ctype}'.")
            pin_usage.setdefault(ref, set()).add(pin)

    for c in components:
        ref = c["ref"]
        ctype = c.get("type", "")
        used = pin_usage.get(ref, set())
        used_count = len(used)

        if ctype in TWO_PIN_TYPES and used_count < 2:
            warnings.append(f"{ref}: type '{ctype}' usually needs 2 connected pins, found {used_count}.")
        elif ctype in THREE_PIN_TYPES and used_count < 2:
            warnings.append(f"{ref}: type '{ctype}' has weak connectivity, found {used_count} connected pins.")
        elif ctype not in {"power_vcc", "power_gnd", "connector_1p"} and used_count == 0:
            warnings.append(f"{ref}: no net connection.")

    ok = len(errors) == 0
    return {
        "ok": ok,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "components": len(components),
            "nets": len(nets),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Validate resolved plan connectivity and pin legality.")
    parser.add_argument("--resolved", required=True, help="Resolved plan JSON path.")
    parser.add_argument("--catalog", required=True, help="Component catalog JSON path.")
    parser.add_argument("--output", required=True, help="Validation report JSON path.")
    parser.add_argument("--strict", action="store_true", help="Return non-zero when errors exist.")
    args = parser.parse_args()

    resolved = load_json(args.resolved)
    catalog = load_json(args.catalog)
    report = validate_resolved_plan(resolved, catalog)

    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Validation report: {out}")
    print(
        f"OK: {report['ok']} | errors: {report['summary']['error_count']} | "
        f"warnings: {report['summary']['warning_count']}"
    )

    if args.strict and report["errors"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
