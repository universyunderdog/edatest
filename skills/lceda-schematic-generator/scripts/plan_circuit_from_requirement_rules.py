#!/usr/bin/env python3
import argparse
import json
import math
import re
from pathlib import Path


def contains_any(text: str, words):
    t = text.lower()
    return any(w.lower() in t for w in words)


def parse_res_value(text: str, default="1K"):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k|m|r|ohm)\b", text, flags=re.IGNORECASE)
    if not m:
        return default
    v = m.group(1)
    u = (m.group(2) or "").lower()
    if u == "k":
        return f"{v}K"
    if u == "m":
        return f"{v}M"
    return f"{v}R"


def parse_supply_voltage(text: str, default=5.0):
    m = re.search(r"(\d+(?:\.\d+)?)\s*v\b", text, flags=re.IGNORECASE)
    if m:
        return float(m.group(1))
    if contains_any(text, ["mcu", "stm32", "gpio", "3.3v", "3v3"]):
        return 3.3
    return default


def parse_led_current_amp(text: str, default_ma=5.0):
    m = re.search(r"(\d+(?:\.\d+)?)\s*ma\b", text, flags=re.IGNORECASE)
    if m:
        return max(1.0, min(30.0, float(m.group(1)))) / 1000.0
    if contains_any(text, ["bright", "high brightness"]):
        return 0.01
    return default_ma / 1000.0


def guess_led_forward_voltage(text: str):
    if contains_any(text, ["red", "amber", "yellow"]):
        return 2.0
    if contains_any(text, ["blue", "white", "green"]):
        return 3.0
    return 2.1


def nearest_e24_ohms(value_ohm: float):
    if value_ohm <= 0:
        return 100.0
    e24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]
    exponent = int(math.floor(math.log10(value_ohm)))
    best = value_ohm
    best_err = float("inf")
    for e in range(exponent - 1, exponent + 2):
        scale = 10 ** e
        for b in e24:
            cand = b * scale
            err = abs(cand - value_ohm)
            if err < best_err:
                best = cand
                best_err = err
    return max(10.0, min(1_000_000.0, best))


def ohms_to_label(value_ohm: float):
    if value_ohm >= 1_000_000:
        return f"{value_ohm / 1_000_000:.2g}M"
    if value_ohm >= 1000:
        return f"{value_ohm / 1000:.3g}K"
    if abs(value_ohm - round(value_ohm)) < 1e-6:
        return f"{int(round(value_ohm))}R"
    return f"{value_ohm:.3g}R"


def parse_role_value(text: str, role_keywords, default):
    value_pattern = r"(\d+(?:\.\d+)?)\s*(k|m|r|ohm)\b"
    for kw in role_keywords:
        m = re.search(rf"{kw}[^\n\r,;:]*?{value_pattern}", text, flags=re.IGNORECASE)
        if m:
            v = m.group(1)
            u = (m.group(2) or "").lower()
            if u == "k":
                return f"{v}K"
            if u == "m":
                return f"{v}M"
            return f"{v}R"
    return default


def infer_led_series_resistor(text: str):
    explicit = parse_role_value(text, ["led", "indicator", "series"], default="")
    if explicit:
        return explicit
    vcc = parse_supply_voltage(text, default=5.0)
    vf = guess_led_forward_voltage(text)
    i = parse_led_current_amp(text, default_ma=5.0)
    if vcc <= vf + 0.1:
        return "100R"
    r = (vcc - vf) / i
    return ohms_to_label(nearest_e24_ohms(r))


def infer_pull_resistor(text: str, pull_up: bool):
    explicit = parse_role_value(text, ["pullup", "pull-up", "pull up"] if pull_up else ["pulldown", "pull-down", "pull down"], default="")
    if explicit:
        return explicit
    if contains_any(text, ["i2c", "iic"]):
        return "4.7K"
    return "10K"


def infer_divider_values(text: str):
    top_explicit = parse_role_value(text, ["top", "upper", "r_top"], default="")
    bot_explicit = parse_role_value(text, ["bottom", "lower", "r_bot"], default="")
    if top_explicit and bot_explicit:
        return top_explicit, bot_explicit
    if top_explicit and not bot_explicit:
        return top_explicit, top_explicit
    if bot_explicit and not top_explicit:
        return bot_explicit, bot_explicit
    return "10K", "10K"


def infer_base_resistor(text: str):
    explicit = parse_role_value(text, ["base", "r_base"], default="")
    return explicit if explicit else "4.7K"


def parse_led_count(text: str):
    t = text.lower()
    patterns = [
        r"(\d+)\s*[- ]?\s*(?:ch|channel|channels|way)\s*(?:led)?",
        r"(\d+)\s*led",
    ]
    for p in patterns:
        m = re.search(p, t)
        if m:
            return max(1, min(16, int(m.group(1))))
    if "led" in t:
        return 1
    return 0


def add_component(components, ctype, ref, value="", role=""):
    for c in components:
        if c["ref"] == ref:
            return
    components.append({"ref": ref, "type": ctype, "value": value, "role": role})


def load_catalog_pin_descriptions():
    catalog_path = Path(__file__).resolve().parent.parent / "references" / "default-component-catalog.json"
    if not catalog_path.is_file():
        return {}
    try:
        with catalog_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        mcu = data.get("types", {}).get("mcu_stm32f103c8t6", {})
        return mcu.get("pin_descriptions", {})
    except Exception:
        return {}


def select_mcu_pin(pin_desc: dict, required_tokens, fallback):
    req = [t.lower() for t in required_tokens]
    for pin, desc in pin_desc.items():
        text = str(desc).lower()
        if all(tok in text for tok in req):
            return str(pin)
    return str(fallback)


def add_net(nets, name, points):
    for n in nets:
        if n["name"] == name:
            seen = {(p["ref"], str(p["pin"])) for p in n["connections"]}
            for p in points:
                key = (p["ref"], str(p["pin"]))
                if key not in seen:
                    n["connections"].append(p)
            return
    nets.append({"name": name, "connections": points})


def connect_chain(nets, chain, source_net, sink_net):
    if not chain:
        return
    add_net(nets, source_net, [{"ref": chain[0][0], "pin": chain[0][1]}])
    add_net(nets, sink_net, [{"ref": chain[-1][0], "pin": chain[-1][2]}])
    for i in range(len(chain) - 1):
        a = chain[i]
        b = chain[i + 1]
        net_name = f"N_{a[0]}_{b[0]}"
        add_net(nets, net_name, [{"ref": a[0], "pin": a[2]}, {"ref": b[0], "pin": b[1]}])


def rule_based_plan(requirement: str):
    text = requirement.strip()
    components = []
    nets = []
    assumptions = []
    blocks = []
    mcu_pin_desc = load_catalog_pin_descriptions()

    add_component(components, "power_vcc", "VCC1", "VCC", "power_rail")
    add_component(components, "power_gnd", "GND1", "GND", "power_rail")
    add_net(nets, "VCC", [{"ref": "VCC1", "pin": "1"}])
    add_net(nets, "GND", [{"ref": "GND1", "pin": "1"}])

    mcu_added = False

    def ensure_mcu_power_connected():
        if not any(c["ref"] == "U1" for c in components):
            return
        # Keep schematic readable: connect one representative VDD/VSS pair.
        # STM32F103C8T6: VDD_1=24, VSS_1=23.
        add_net(nets, "VCC", [{"ref": "U1", "pin": "24"}])
        add_net(nets, "GND", [{"ref": "U1", "pin": "23"}])

    led_count = parse_led_count(text)
    has_button = contains_any(text, ["button", "switch", "key"])
    led_amp_requested = (
        contains_any(text, ["led", "发光二极管"])
        and contains_any(text, ["gpio", "mcu", "microcontroller", "单片机"])
        and contains_any(text, ["transistor", "npn", "nmos", "mosfet", "bjt", "amplifier", "driver", "放大", "驱动"])
    )

    if led_count > 0 and not led_amp_requested:
        blocks.append("generic-led-control")
        r_value = infer_led_series_resistor(text)
        for i in range(1, led_count + 1):
            led_ref = f"LED{i}"
            res_ref = f"R{i}"
            sw_ref = f"SW{i}"
            add_component(components, "resistor", res_ref, r_value, "series_limit")
            add_component(components, "led", led_ref, "", "indicator")
            if has_button:
                add_component(components, "switch_4pin", sw_ref, "", "input_switch")
                chain = [(sw_ref, "1", "2"), (res_ref, "1", "2"), (led_ref, "2", "1")]
            else:
                chain = [(res_ref, "1", "2"), (led_ref, "2", "1")]
            connect_chain(nets, chain, "VCC", "GND")

    if contains_any(text, ["divider", "resistor divider", "voltage divider"]):
        blocks.append("resistor-divider")
        r_top, r_bot = infer_divider_values(text)
        add_component(components, "resistor", "R_TOP", r_top, "divider_top")
        add_component(components, "resistor", "R_BOT", r_bot, "divider_bottom")
        add_component(components, "header_1x1", "OUT1", "VOUT", "divider_output")
        connect_chain(nets, [("R_TOP", "1", "2"), ("R_BOT", "1", "2")], "VCC", "GND")
        add_net(
            nets,
            "VOUT",
            [{"ref": "R_TOP", "pin": "2"}, {"ref": "R_BOT", "pin": "1"}, {"ref": "OUT1", "pin": "1"}],
        )

    if contains_any(text, ["pullup", "pull-up", "pull up"]):
        blocks.append("pullup")
        r_value = infer_pull_resistor(text, pull_up=True)
        add_component(components, "resistor", "R_PULL", r_value, "pullup")
        add_component(components, "header_1x1", "SIG1", "SIG", "signal")
        add_net(nets, "SIG", [{"ref": "R_PULL", "pin": "2"}, {"ref": "SIG1", "pin": "1"}])
        add_net(nets, "VCC", [{"ref": "R_PULL", "pin": "1"}])

    if contains_any(text, ["pulldown", "pull-down", "pull down"]):
        blocks.append("pulldown")
        r_value = infer_pull_resistor(text, pull_up=False)
        add_component(components, "resistor", "R_PULL", r_value, "pulldown")
        add_component(components, "header_1x1", "SIG1", "SIG", "signal")
        add_net(nets, "SIG", [{"ref": "R_PULL", "pin": "2"}, {"ref": "SIG1", "pin": "1"}])
        add_net(nets, "GND", [{"ref": "R_PULL", "pin": "1"}])

    if contains_any(text, ["stm32", "mcu", "microcontroller", "单片机"]):
        blocks.append("mcu-core")
        add_component(components, "mcu_stm32f103c8t6", "U1", "STM32F103C8T6", "mcu")
        mcu_added = True
        assumptions.append("MCU core is added. Peripheral nets must be explicitly requested.")

    if contains_any(text, ["npn", "pnp", "nmos", "pmos", "mosfet", "三极管"]):
        blocks.append("transistor-stage")
        if contains_any(text, ["npn"]):
            add_component(components, "bjt_npn", "Q1", "", "transistor")
        if contains_any(text, ["pnp"]):
            add_component(components, "bjt_pnp", "Q2", "", "transistor")
        if contains_any(text, ["nmos", "nmosfet"]):
            add_component(components, "mos_n", "Q3", "", "transistor")
        if contains_any(text, ["pmos", "pmosfet"]):
            add_component(components, "mos_p", "Q4", "", "transistor")
        assumptions.append("Transistor devices are added as requested; drive/bias networks are not inferred.")

    if contains_any(text, ["oled", "ssd1306", "i2c", "iic", "显示屏"]):
        blocks.append("oled-i2c")
        add_component(components, "oled_0p96_4p", "OLED1", "OLED", "display_oled")
        if not any(c["ref"] == "U1" for c in components):
            add_component(components, "mcu_stm32f103c8t6", "U1", "STM32F103C8T6", "mcu")
            mcu_added = True
            if "mcu-core" not in blocks:
                blocks.append("mcu-core")
        add_net(nets, "VCC", [{"ref": "OLED1", "pin": "2"}])
        add_net(nets, "GND", [{"ref": "OLED1", "pin": "1"}])
        scl_pin = select_mcu_pin(mcu_pin_desc, ["i2c", "scl"], fallback="42")
        sda_pin = select_mcu_pin(mcu_pin_desc, ["i2c", "sda"], fallback="43")
        add_net(nets, "I2C_SCL", [{"ref": "U1", "pin": scl_pin}, {"ref": "OLED1", "pin": "3"}])
        add_net(nets, "I2C_SDA", [{"ref": "U1", "pin": sda_pin}, {"ref": "OLED1", "pin": "4"}])
        assumptions.append("Assumed OLED-4P pin map: 1=GND, 2=VCC, 3=SCL, 4=SDA.")

    if led_amp_requested:
        blocks.append("gpio-led-amplifier")
        add_component(components, "bjt_npn", "Q1", "", "led_driver")
        add_component(components, "resistor", "R_BASE", infer_base_resistor(text), "base_limit")
        add_component(components, "resistor", "R_BLEED", "100K", "base_pulldown")
        add_component(components, "resistor", "R_LED", infer_led_series_resistor(text), "led_limit")
        add_component(components, "led", "LED_PWR", "", "power_led")
        if not any(c["ref"] == "U1" for c in components):
            add_component(components, "mcu_stm32f103c8t6", "U1", "STM32F103C8T6", "mcu")
            mcu_added = True
            if "mcu-core" not in blocks:
                blocks.append("mcu-core")

        add_net(nets, "VCC", [{"ref": "R_LED", "pin": "1"}])
        gpio_pin = select_mcu_pin(mcu_pin_desc, ["gpio"], fallback="18")
        add_net(nets, "GPIO_LED", [{"ref": "U1", "pin": gpio_pin}, {"ref": "R_BASE", "pin": "1"}])
        add_net(
            nets,
            "N_BASE",
            [{"ref": "R_BASE", "pin": "2"}, {"ref": "Q1", "pin": "B"}, {"ref": "R_BLEED", "pin": "2"}],
        )
        add_net(nets, "N_LED_DRV", [{"ref": "R_LED", "pin": "2"}, {"ref": "LED_PWR", "pin": "2"}])
        add_net(nets, "N_COLLECTOR", [{"ref": "LED_PWR", "pin": "1"}, {"ref": "Q1", "pin": "C"}])
        add_net(nets, "GND", [{"ref": "Q1", "pin": "E"}, {"ref": "R_BLEED", "pin": "1"}])
        assumptions.append("LED driver uses NPN low-side switch; GPIO drives base through R_BASE.")

    if mcu_added:
        ensure_mcu_power_connected()
        assumptions.append("MCU power is auto-connected using one representative VDD/VSS pin pair.")

    if not blocks:
        assumptions.append("No clear topology detected. Inserted one LED branch as safe fallback.")
        add_component(components, "resistor", "R1", "1K", "series_limit")
        add_component(components, "led", "LED1", "", "indicator")
        connect_chain(nets, [("R1", "1", "2"), ("LED1", "2", "1")], "VCC", "GND")
        blocks.append("fallback-led")

    assumptions.insert(0, "Deterministic rule parser used. No external LLM call.")

    return {
        "requirement": text,
        "title": "Auto-Planned-Schematic",
        "blocks": blocks,
        "components": components,
        "nets": nets,
        "assumptions": assumptions,
        "planner": "rule_based",
    }


def main():
    parser = argparse.ArgumentParser(description="Plan a circuit graph from natural language requirement with deterministic rules.")
    parser.add_argument("--requirement", required=True, help="User requirement text.")
    parser.add_argument("--output", required=True, help="Output plan json.")
    parser.add_argument("--mode", choices=["rule", "heuristic", "auto", "llm"], default="rule")
    parser.add_argument("--model", default="", help="Deprecated. Reserved for compatibility.")
    args = parser.parse_args()

    plan = rule_based_plan(args.requirement)
    if args.mode.lower() in ("llm", "auto"):
        plan["assumptions"].append(f"Mode '{args.mode}' is deprecated and mapped to 'rule'.")

    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Generated plan: {out}")
    print(f"Planner: {plan.get('planner', 'unknown')}")
    print(f"Blocks: {', '.join(plan.get('blocks', []))}")


if __name__ == "__main__":
    main()
