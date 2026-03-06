#!/usr/bin/env python3
import argparse
import json
import re
from pathlib import Path


DEVICE_RES = "749c80bdc78545a18163c01329e28036"
DEVICE_LED = "358d168dffbb42558f88d14ca108e6bd"
DEVICE_VCC = "2d59794e141340b0a0b29863b0d99c84"
DEVICE_GND = "9f10b366e7ae4374a85535f529c00bb6"
DEVICE_HDR = "76d1bfd5ae7e4022945a692c61d1bbf7"


def normalize_res_value(text: str, default="10K"):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k|K|m|M|r|R|ohm|OHM|欧|Ω)?", text)
    if not m:
        return default
    value = m.group(1)
    unit = m.group(2) or ""
    unit_map = {"k": "K", "K": "K", "m": "M", "M": "M", "r": "R", "R": "R", "ohm": "R", "OHM": "R", "欧": "R", "Ω": "R"}
    return f"{value}{unit_map.get(unit, '')}"


def parse_led_count(text: str):
    m = re.search(r"(\d+)\s*(路|个|颗)?\s*led", text, flags=re.IGNORECASE)
    if m:
        return max(1, min(16, int(m.group(1))))
    m = re.search(r"(\d+)\s*路", text)
    if m and "led" in text.lower():
        return max(1, min(16, int(m.group(1))))
    if "多路" in text:
        return 4
    return 1


def has_any(text: str, keywords):
    t = text.lower()
    return any(k.lower() in t for k in keywords)


def comp(device_uuid, designator, name, x, y):
    return {"device_uuid": device_uuid, "designator": designator, "name": name, "x": x, "y": y}


def wire(segments, net):
    return {"segments": segments, "net": net}


def build_led_driver_spec(prompt: str):
    count = parse_led_count(prompt)
    value = normalize_res_value(prompt, default="1K")

    # Coordinates chosen to avoid overlap/crossings for ladder topology.
    x_vcc = 220
    x_left_bus = 400
    x_r = 420
    x_led = 620
    x_right_bus = 640
    x_gnd = 860
    y_top = 200
    y_base = 280
    dy = 90

    components = [
        comp(DEVICE_VCC, "VCC1", "VCC", x_vcc, y_top),
        comp(DEVICE_HDR, "H1", "VIN", x_vcc - 60, y_top),
        comp(DEVICE_GND, "GND1", "GND", x_gnd, y_top),
        comp(DEVICE_HDR, "H2", "GND_IN", x_gnd - 60, y_top),
    ]

    wires = [
        wire([[x_vcc, y_top, x_left_bus, y_top]], "VCC"),
        wire([[x_vcc - 90, y_top, x_vcc, y_top]], "VCC"),
        wire([[x_right_bus, y_top, x_gnd, y_top]], "GND"),
        wire([[x_gnd - 90, y_top, x_gnd, y_top]], "GND"),
    ]

    for i in range(1, count + 1):
        y = y_base + (i - 1) * dy
        r = f"R{i}"
        led = f"LED{i}"
        components.append(comp(DEVICE_RES, r, value, x_r, y))
        components.append(comp(DEVICE_LED, led, "", x_led, y))

        wires.append(wire([[x_left_bus, y_top, x_left_bus, y]], "VCC"))
        wires.append(wire([[x_left_bus, y, x_r - 20, y]], "VCC"))

        wires.append(wire([[x_r + 20, y, x_led - 20, y]], f"LED_CH{i}"))

        wires.append(wire([[x_led + 20, y, x_right_bus, y]], "GND"))
        wires.append(wire([[x_right_bus, y_top, x_right_bus, y]], "GND"))

    return {
        "project_title": f"Auto-LED-Driver-{count}ch",
        "sheet_name": "P1",
        "components": components,
        "wires": wires,
        "analysis": {
            "topology": "parallel_led_branches",
            "branches": count,
            "resistor_value": value,
            "notes": ["Each channel is VCC -> resistor -> LED -> GND.", "Wires are generated explicitly for stable import."]
        },
    }


def build_divider_spec(prompt: str):
    value = normalize_res_value(prompt, default="10K")

    x_vcc = 220
    x_r = 460
    x_mid = 560
    x_out = 700
    x_gnd = 220
    y_vcc = 200
    y_mid = 280
    y_gnd = 360

    components = [
        comp(DEVICE_VCC, "VCC1", "VCC", x_vcc, y_vcc),
        comp(DEVICE_GND, "GND1", "GND", x_gnd, y_gnd),
        comp(DEVICE_HDR, "H1", "VIN", x_vcc - 60, y_vcc),
        comp(DEVICE_HDR, "H2", "GND_IN", x_gnd - 60, y_gnd),
        comp(DEVICE_RES, "R1", value, x_r, y_vcc),
        comp(DEVICE_RES, "R2", value, x_r, y_gnd),
        comp(DEVICE_HDR, "H3", "VOUT", x_out, y_mid),
    ]

    wires = [
        wire([[x_vcc - 90, y_vcc, x_vcc, y_vcc], [x_vcc, y_vcc, x_r - 20, y_vcc]], "VCC"),
        wire([[x_gnd - 90, y_gnd, x_gnd, y_gnd], [x_gnd, y_gnd, x_r - 20, y_gnd]], "GND"),
        wire([[x_r + 20, y_vcc, x_mid, y_vcc], [x_mid, y_vcc, x_mid, y_mid]], "VOUT"),
        wire([[x_r + 20, y_gnd, x_mid, y_gnd], [x_mid, y_gnd, x_mid, y_mid]], "VOUT"),
        wire([[x_mid, y_mid, x_out - 30, y_mid]], "VOUT"),
    ]

    return {
        "project_title": "Auto-Voltage-Divider",
        "sheet_name": "P1",
        "components": components,
        "wires": wires,
        "analysis": {
            "topology": "resistor_divider",
            "resistor_value": value,
            "notes": ["R1 from VCC to VOUT, R2 from VOUT to GND."]
        },
    }


def build_pull_spec(prompt: str, pull_up: bool):
    value = normalize_res_value(prompt, default="10K")

    x_vcc = 220
    x_gnd = 220
    x_r = 460
    x_sig = 700
    y_vcc = 200
    y_sig = 280
    y_gnd = 360

    components = [
        comp(DEVICE_VCC, "VCC1", "VCC", x_vcc, y_vcc),
        comp(DEVICE_GND, "GND1", "GND", x_gnd, y_gnd),
        comp(DEVICE_HDR, "H1", "VIN", x_vcc - 60, y_vcc),
        comp(DEVICE_HDR, "H2", "GND_IN", x_gnd - 60, y_gnd),
        comp(DEVICE_RES, "R1", value, x_r, y_sig),
        comp(DEVICE_HDR, "H3", "SIG", x_sig, y_sig),
    ]

    wires = [
        wire([[x_vcc - 90, y_vcc, x_vcc, y_vcc]], "VCC"),
        wire([[x_gnd - 90, y_gnd, x_gnd, y_gnd]], "GND"),
        wire([[x_r + 20, y_sig, x_sig - 30, y_sig]], "SIG"),
    ]

    if pull_up:
        wires.append(wire([[x_vcc, y_vcc, x_r - 20, y_vcc], [x_r - 20, y_vcc, x_r - 20, y_sig]], "VCC"))
    else:
        wires.append(wire([[x_gnd, y_gnd, x_r - 20, y_gnd], [x_r - 20, y_gnd, x_r - 20, y_sig]], "GND"))

    return {
        "project_title": "Auto-Pullup" if pull_up else "Auto-Pulldown",
        "sheet_name": "P1",
        "components": components,
        "wires": wires,
        "analysis": {
            "topology": "pullup" if pull_up else "pulldown",
            "resistor_value": value,
            "notes": ["SIG net exported to H3."]
        },
    }


def prompt_to_spec(prompt: str):
    p = prompt.strip()
    if not p:
        raise ValueError("Prompt is empty.")

    if has_any(p, ["分压", "divider"]):
        return build_divider_spec(p)
    if has_any(p, ["上拉", "pullup", "pull-up"]):
        return build_pull_spec(p, pull_up=True)
    if has_any(p, ["下拉", "pulldown", "pull-down"]):
        return build_pull_spec(p, pull_up=False)
    if has_any(p, ["led", "指示灯", "发光二极管"]):
        return build_led_driver_spec(p)

    spec = build_led_driver_spec("1 led 1k")
    spec["analysis"]["notes"].append("Fallback pattern used because no known topology keyword was found.")
    return spec


def main():
    parser = argparse.ArgumentParser(description="Convert natural language prompt to schematic spec JSON.")
    parser.add_argument("--prompt", required=True, help="Natural language description.")
    parser.add_argument("--output", required=True, help="Output spec JSON path.")
    args = parser.parse_args()

    spec = prompt_to_spec(args.prompt)
    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"Generated spec: {out}")
    print(f"Topology: {spec.get('analysis', {}).get('topology', 'unknown')}")


if __name__ == "__main__":
    main()