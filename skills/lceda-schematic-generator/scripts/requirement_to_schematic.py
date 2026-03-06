#!/usr/bin/env python3
import argparse
import subprocess
import sys
from pathlib import Path


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr.rstrip(), file=sys.stderr)
        raise RuntimeError(f"Command failed: {' '.join(cmd)}")


def main():
    parser = argparse.ArgumentParser(description="Requirement -> plan -> catalog resolve -> spec -> schematic.")
    parser.add_argument("--requirement", required=True, help="Natural language requirement.")
    parser.add_argument("--template", required=True, help="Template project folder.")
    parser.add_argument("--output", required=True, help="Output project folder.")
    parser.add_argument("--catalog", default="", help="Component catalog json path.")
    parser.add_argument("--workspace", default="", help="Optional working directory for intermediate json files.")
    parser.add_argument("--planner-mode", choices=["rule", "heuristic", "auto", "llm"], default="rule")
    parser.add_argument("--planner-model", default="", help="Deprecated. Reserved for compatibility.")
    parser.add_argument(
        "--device-source-project",
        action="append",
        default=[],
        help="Extra project path to import missing devices/symbols/footprints during generation.",
    )
    parser.add_argument(
        "--no-auto-device-source",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Disable auto-scan of neighbor projects for missing device UUIDs.",
    )
    parser.add_argument(
        "--strict-net-check",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Fail pipeline when connectivity validation finds hard errors.",
    )
    parser.add_argument("--placement-margin", type=float, default=30.0)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    here = Path(__file__).resolve().parent
    workspace = Path(args.workspace).resolve() if args.workspace else Path(args.output).resolve().parent
    workspace.mkdir(parents=True, exist_ok=True)

    plan_path = workspace / (Path(args.output).name + ".plan.json")
    resolved_path = workspace / (Path(args.output).name + ".resolved.json")
    validation_path = workspace / (Path(args.output).name + ".validate.json")
    spec_path = workspace / (Path(args.output).name + ".spec.json")

    catalog = Path(args.catalog).resolve() if args.catalog else (here.parent / "references" / "default-component-catalog.json")

    plan_cmd = [
        sys.executable,
        str(here / "plan_circuit_from_requirement_rules.py"),
        "--requirement",
        args.requirement,
        "--output",
        str(plan_path),
        "--mode",
        args.planner_mode,
    ]
    if args.planner_model:
        plan_cmd.extend(["--model", args.planner_model])
    run(plan_cmd)

    run([
        sys.executable,
        str(here / "resolve_components_from_catalog.py"),
        "--plan",
        str(plan_path),
        "--catalog",
        str(catalog),
        "--output",
        str(resolved_path),
    ])

    validate_cmd = [
        sys.executable,
        str(here / "validate_resolved_plan.py"),
        "--resolved",
        str(resolved_path),
        "--catalog",
        str(catalog),
        "--output",
        str(validation_path),
    ]
    if args.strict_net_check:
        validate_cmd.append("--strict")
    run(validate_cmd)

    run([sys.executable, str(here / "resolved_plan_to_spec.py"), "--resolved", str(resolved_path), "--output", str(spec_path)])

    cmd = [
        sys.executable,
        str(here / "generate_lceda_schematic.py"),
        "--template",
        str(Path(args.template).resolve()),
        "--output",
        str(Path(args.output).resolve()),
        "--spec",
        str(spec_path),
        "--placement-margin",
        str(args.placement_margin),
    ]
    for src in args.device_source_project:
        cmd.extend(["--device-source-project", str(Path(src).resolve())])
    if args.no_auto_device_source:
        cmd.append("--no-auto-device-source")
    if args.force:
        cmd.append("--force")
    run(cmd)

    print(f"Done. Project: {Path(args.output).resolve()}")
    print(f"Plan: {plan_path}")
    print(f"Resolved: {resolved_path}")
    print(f"Validation: {validation_path}")
    print(f"Spec: {spec_path}")


if __name__ == "__main__":
    main()
