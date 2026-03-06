#!/usr/bin/env python3
import argparse
import json
from pathlib import Path


def load_json(path):
    with Path(path).open("r", encoding="utf-8") as f:
        return json.load(f)


def normalize_key(text: str):
    return "".join(ch for ch in text.lower() if ch.isalnum())


def find_catalog_entry(ctype: str, types: dict):
    if ctype in types:
        return ctype, types[ctype], "exact"

    normalized_target = normalize_key(ctype)
    for key, entry in types.items():
        aliases = entry.get("aliases", [])
        for alias in aliases:
            if normalize_key(alias) == normalized_target:
                return key, entry, "alias"

    for key, entry in types.items():
        if normalize_key(key) == normalized_target:
            return key, entry, "normalized"

    return None, None, "missing"


PIN_ALIAS_BY_TYPE = {
    "bjt_npn": {"1": "B", "2": "C", "3": "E", "b": "B", "c": "C", "e": "E"},
    "bjt_pnp": {"1": "B", "2": "C", "3": "E", "b": "B", "c": "C", "e": "E"},
    "mos_n": {"1": "G", "2": "D", "3": "S", "g": "G", "d": "D", "s": "S"},
    "mos_p": {"1": "G", "2": "D", "3": "S", "g": "G", "d": "D", "s": "S"},
}


def normalize_pin_for_type(pin, ctype: str):
    token = str(pin)
    alias_map = PIN_ALIAS_BY_TYPE.get(ctype, {})
    return alias_map.get(token, alias_map.get(token.lower(), token))


def normalize_net_pins(nets, resolved_components):
    comp_type_by_ref = {c["ref"]: c["type"] for c in resolved_components}
    normalized = []
    for n in nets:
        conns = []
        for p in n.get("connections", []):
            ref = p.get("ref", "")
            ctype = comp_type_by_ref.get(ref, "")
            conns.append(
                {
                    "ref": ref,
                    "pin": normalize_pin_for_type(p.get("pin", ""), ctype),
                }
            )
        normalized.append({"name": n.get("name", ""), "connections": conns})
    return normalized


def resolve_plan(plan, catalog, allow_placeholder=True):
    types = catalog.get("types", {})
    placeholder_type = catalog.get("placeholder_type", "connector_1p")

    resolved_components = []
    unresolved = []

    for c in plan.get("components", []):
        ctype = c["type"]
        ref = c["ref"]
        resolved_type, entry, match_mode = find_catalog_entry(ctype, types)

        if entry:
            # Catalog-first for symbol/pin/type resolution.
            # If user requirement provides an explicit value, keep it as displayed name/value.
            requested_value = c.get("value", "")
            default_name = entry.get("default_name", "")
            resolved_name = requested_value if requested_value else default_name
            resolved_components.append(
                {
                    "ref": ref,
                    "type": resolved_type,
                    "device_uuid": entry["device_uuid"],
                    "name": resolved_name,
                    "resolved": True,
                    "source_type": ctype,
                    "role": c.get("role", ""),
                    "requested_value": requested_value,
                    "catalog_pins": entry.get("pins", []),
                    "catalog_pin_descriptions": entry.get("pin_descriptions", {}),
                    "resolution": {
                        "source": "local_catalog",
                        "match_mode": match_mode,
                    },
                }
            )
            continue

        unresolved.append({"ref": ref, "type": ctype, "reason": "missing_in_catalog"})

        if allow_placeholder and placeholder_type in types:
            p = types[placeholder_type]
            resolved_components.append(
                {
                    "ref": ref,
                    "type": placeholder_type,
                    "device_uuid": p["device_uuid"],
                    "name": f"UNRESOLVED:{ctype}",
                    "resolved": False,
                    "source_type": ctype,
                    "role": c.get("role", ""),
                    "requested_value": c.get("value", ""),
                    "catalog_pins": p.get("pins", []),
                    "catalog_pin_descriptions": p.get("pin_descriptions", {}),
                    "resolution": {
                        "source": "local_catalog",
                        "match_mode": "placeholder",
                    },
                }
            )

    return {
        "requirement": plan.get("requirement", ""),
        "title": plan.get("title", "Auto-Planned-Schematic"),
        "blocks": plan.get("blocks", []),
        "components": resolved_components,
        "nets": normalize_net_pins(plan.get("nets", []), resolved_components),
        "unresolved": unresolved,
        "assumptions": plan.get("assumptions", [])
    }


def main():
    parser = argparse.ArgumentParser(description="Resolve planned components against local catalog.")
    parser.add_argument("--plan", required=True, help="Input plan json.")
    parser.add_argument("--catalog", required=True, help="Catalog json.")
    parser.add_argument("--output", required=True, help="Resolved plan json output.")
    parser.add_argument("--no-placeholder", action="store_true", help="Do not map missing parts to placeholder symbols.")
    args = parser.parse_args()

    plan = load_json(args.plan)
    catalog = load_json(args.catalog)
    resolved = resolve_plan(plan, catalog, allow_placeholder=not args.no_placeholder)

    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(resolved, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Resolved plan: {out}")
    print(f"Components: {len(resolved['components'])}, unresolved: {len(resolved['unresolved'])}")


if __name__ == "__main__":
    main()
