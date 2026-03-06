#!/usr/bin/env python3
import argparse
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path


def contains_any(text: str, words):
    t = text.lower()
    return any(w.lower() in t for w in words)


def parse_res_value(text: str, default="1K"):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k|K|m|M|r|R|ohm|OHM|欧|Ω)", text)
    if not m:
        return default
    v = m.group(1)
    u = (m.group(2) or "").upper()
    if u == "K":
        return f"{v}K"
    if u == "M":
        return f"{v}M"
    return f"{v}R"


def parse_led_count(text: str):
    t = text.lower()
    m = re.search(r"(\d+)\s*(路|个|颗)?\s*led", t)
    if m:
        return max(1, min(16, int(m.group(1))))
    m = re.search(r"(\d+)\s*路", t)
    if m and ("led" in t or "指示灯" in text or "发光二极管" in text):
        return max(1, min(16, int(m.group(1))))
    if "led" in t or "指示灯" in text or "发光二极管" in text:
        return 1
    return 0


def add_component(components, ctype, ref, value="", role=""):
    for c in components:
        if c["ref"] == ref:
            return
    components.append({"ref": ref, "type": ctype, "value": value, "role": role})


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


def heuristic_plan(requirement: str):
    text = requirement.strip()
    components = []
    nets = []
    assumptions = []
    blocks = []

    add_component(components, "power_vcc", "VCC1", "VCC", "power_rail")
    add_component(components, "power_gnd", "GND1", "GND", "power_rail")
    add_net(nets, "VCC", [{"ref": "VCC1", "pin": "1"}])
    add_net(nets, "GND", [{"ref": "GND1", "pin": "1"}])

    led_count = parse_led_count(text)
    has_button = contains_any(text, ["button", "switch", "key", "按键", "按钮", "开关"])
    if led_count > 0:
        blocks.append("generic-led-control")
        r_value = parse_res_value(text, default="1K")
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

    if contains_any(text, ["stm32", "mcu", "单片机", "microcontroller"]):
        blocks.append("mcu-core")
        add_component(components, "mcu_stm32f103c8t6", "U1", "STM32F103C8T6", "mcu")
        assumptions.append("MCU added; peripheral nets are not auto-expanded without explicit requirement.")

    if contains_any(text, ["npn", "pnp", "mos", "mosfet", "三极管", "场效应管"]):
        blocks.append("transistor-stage")
        if contains_any(text, ["npn", "三极管"]):
            add_component(components, "bjt_npn", "Q1", "", "transistor")
        if contains_any(text, ["pnp"]):
            add_component(components, "bjt_pnp", "Q2", "", "transistor")
        if contains_any(text, ["nmos", "n_mos", "nmosfet", "n沟道"]):
            add_component(components, "mos_n", "Q3", "", "transistor")
        if contains_any(text, ["pmos", "p_mos", "pmosfet", "p沟道"]):
            add_component(components, "mos_p", "Q4", "", "transistor")

    if not blocks:
        assumptions.append("No clear topology detected; inserted one LED branch.")
        add_component(components, "resistor", "R1", "1K", "series_limit")
        add_component(components, "led", "LED1", "", "indicator")
        connect_chain(nets, [("R1", "1", "2"), ("LED1", "2", "1")], "VCC", "GND")
        blocks.append("fallback-led")

    return {
        "requirement": text,
        "title": "Auto-Planned-Schematic",
        "blocks": blocks,
        "components": components,
        "nets": nets,
        "assumptions": assumptions,
        "planner": "heuristic",
    }


def extract_first_json_object(text: str):
    start = text.find("{")
    if start < 0:
        raise ValueError("No JSON object found in LLM output.")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    raise ValueError("Unterminated JSON object in LLM output.")


def llm_plan(requirement: str, model: str):
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required for LLM planner mode.")

    prompt = (
        "You are an electronics schematic planner. "
        "Convert user requirement into a JSON plan with keys: "
        "title, blocks, components, nets, assumptions. "
        "components: [{ref,type,value,role}] "
        "nets: [{name,connections:[{ref,pin}]}]. "
        "Use only abstract type names; do not use UUIDs. "
        "Prefer complete electrical connectivity and explicit control/power nets. "
        "Return JSON only.\n\n"
        f"Requirement:\n{requirement}"
    )

    payload = {
        "model": model,
        "input": [
            {"role": "system", "content": [{"type": "input_text", "text": "Return strict JSON only."}]},
            {"role": "user", "content": [{"type": "input_text", "text": prompt}]},
        ],
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=data,
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"LLM HTTP error: {e.code} {e.reason}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"LLM network error: {e.reason}") from e

    response = json.loads(body)
    text = response.get("output_text")
    if not text:
        # Fallback parse for alternative response shapes.
        chunks = []
        for item in response.get("output", []):
            for c in item.get("content", []):
                if c.get("type") in ("output_text", "text") and c.get("text"):
                    chunks.append(c["text"])
        text = "\n".join(chunks).strip()
    if not text:
        raise RuntimeError("LLM output is empty.")

    plan_json = extract_first_json_object(text)
    plan = json.loads(plan_json)
    plan["requirement"] = requirement
    plan["planner"] = "llm"
    return plan


def validate_plan_schema(plan: dict):
    for key in ["title", "blocks", "components", "nets", "assumptions"]:
        if key not in plan:
            raise ValueError(f"Plan missing required key: {key}")
    if not isinstance(plan["components"], list) or not isinstance(plan["nets"], list):
        raise ValueError("Invalid plan schema: components/nets must be lists.")


def plan_from_requirement(requirement: str, mode: str, model: str):
    if mode in ("llm", "auto"):
        try:
            plan = llm_plan(requirement, model=model)
            validate_plan_schema(plan)
            return plan
        except Exception as e:
            if mode == "llm":
                raise
            fallback = heuristic_plan(requirement)
            fallback["assumptions"].append(f"LLM planner fallback triggered: {e}")
            return fallback
    return heuristic_plan(requirement)


def main():
    parser = argparse.ArgumentParser(description="Plan a circuit graph from natural language requirement.")
    parser.add_argument("--requirement", required=True, help="User requirement text.")
    parser.add_argument("--output", required=True, help="Output plan json.")
    parser.add_argument("--mode", choices=["auto", "llm", "heuristic"], default="auto")
    parser.add_argument("--model", default=os.environ.get("SCHEMATIC_PLANNER_MODEL", "gpt-4.1-mini"))
    args = parser.parse_args()

    plan = plan_from_requirement(args.requirement, mode=args.mode, model=args.model)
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
