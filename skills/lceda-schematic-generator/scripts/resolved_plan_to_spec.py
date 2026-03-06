#!/usr/bin/env python3
import argparse
import json
import re
from pathlib import Path


def load_json(path):
    with Path(path).open("r", encoding="utf-8") as f:
        return json.load(f)


def assign_positions(components):
    # Deterministic topology-friendly placement:
    # power -> switch -> R/C/L -> active/output
    columns = {
        "power": 220,
        "switch": 360,
        "passive": 520,
        "active": 700,
        "output": 900,
    }
    row_step = 120
    row = 0
    next_misc_row = 0
    power_row_top = 200
    power_row_bottom = 360

    def ref_index(ref):
        m = re.search(r"(\d+)$", ref or "")
        if not m:
            return None
        return int(m.group(1))

    def classify(ctype, role):
        if ctype in {"power_vcc", "power_gnd"}:
            return "power"
        if ctype in {"switch_2pin"} or "switch" in role:
            return "switch"
        if ctype in {"resistor", "capacitor", "inductor"}:
            return "passive"
        if ctype in {"led", "bjt_npn", "bjt_pnp", "mos_n", "mos_p", "mcu_stm32f103c8t6"}:
            return "active"
        if ctype in {"connector_1p"} or "output" in role:
            return "output"
        return "active"

    placed = []
    for c in components:
        ref = c["ref"]
        role = c.get("role", "")
        ctype = c.get("type", "")
        group = classify(ctype, role)

        idx = ref_index(ref)

        if ctype == "power_vcc":
            x = columns["power"]
            y = power_row_top
        elif ctype == "power_gnd":
            x = columns["power"]
            y = power_row_bottom
        elif ctype == "mcu_stm32f103c8t6":
            x = columns["active"]
            y = 240
        elif ctype in {"bjt_npn", "bjt_pnp", "mos_n", "mos_p"}:
            x = columns["active"]
            y = 480
        elif ctype == "oled_0p96_4p":
            x = columns["output"]
            y = 320
        else:
            x = columns[group]
            if idx is not None:
                y = 240 + (idx - 1) * row_step
            else:
                y = 240 + max(row, next_misc_row) * row_step
                next_misc_row += 1
            row = max(row, int((y - 240) / row_step) + 1)

        if ctype == "resistor" and role == "base_limit":
            x = columns["passive"]
            y = 360
        elif ctype == "resistor" and role == "base_pulldown":
            x = columns["passive"]
            y = 520
        elif ctype == "resistor" and role == "led_limit":
            x = columns["passive"]
            y = 680
        elif ctype == "led" and role == "power_led":
            x = columns["active"]
            y = 680

        placed.append(
            {
                "device_uuid": c["device_uuid"],
                "designator": ref,
                "name": c.get("name", ""),
                "type": ctype,
                "role": role,
                "catalog_pins": c.get("catalog_pins", []),
                "catalog_pin_descriptions": c.get("catalog_pin_descriptions", {}),
                "x": x,
                "y": y,
                "suppress_designator": ctype in ["power_vcc", "power_gnd"],
                "suppress_name": ctype in ["power_vcc", "power_gnd"],
            }
        )
    return placed


def resolved_to_spec(resolved):
    components = assign_positions(resolved.get("components", []))

    nets = []
    for net in resolved.get("nets", []):
        conns = []
        for p in net.get("connections", []):
            conns.append({"component": p["ref"], "pin": p["pin"]})
        nets.append({"name": net["name"], "connections": conns})

    return {
        "project_title": resolved.get("title", "Auto-Planned-Schematic"),
        "sheet_name": "P1",
        "components": components,
        "nets": nets,
        "planning": {
            "blocks": resolved.get("blocks", []),
            "unresolved_count": len(resolved.get("unresolved", [])),
            "assumptions": resolved.get("assumptions", []),
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Convert resolved plan to generator spec json.")
    parser.add_argument("--resolved", required=True, help="Resolved plan json.")
    parser.add_argument("--output", required=True, help="Output spec json.")
    args = parser.parse_args()

    resolved = load_json(args.resolved)
    spec = resolved_to_spec(resolved)

    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Generated spec: {out}")


if __name__ == "__main__":
    main()
