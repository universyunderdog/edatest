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
    parser = argparse.ArgumentParser(description="Natural language to LCSC/EDA schematic project.")
    parser.add_argument("--prompt", required=True, help="Natural language circuit request.")
    parser.add_argument("--template", required=True, help="Template project folder.")
    parser.add_argument("--output", required=True, help="Output project folder.")
    parser.add_argument("--spec-out", default="", help="Optional path for generated spec json.")
    parser.add_argument("--placement-margin", type=float, default=30.0, help="Pass-through to generator.")
    parser.add_argument("--force", action="store_true", help="Overwrite output project.")
    args = parser.parse_args()

    here = Path(__file__).resolve().parent
    spec_script = here / "natural_language_to_spec.py"
    gen_script = here / "generate_lceda_schematic.py"

    spec_out = Path(args.spec_out).resolve() if args.spec_out else Path(args.output).resolve().with_suffix(".spec.json")

    run([sys.executable, str(spec_script), "--prompt", args.prompt, "--output", str(spec_out)])

    cmd = [
        sys.executable,
        str(gen_script),
        "--template",
        str(Path(args.template).resolve()),
        "--output",
        str(Path(args.output).resolve()),
        "--spec",
        str(spec_out),
        "--placement-margin",
        str(args.placement_margin),
    ]
    if args.force:
        cmd.append("--force")
    run(cmd)

    print(f"Done. Project: {Path(args.output).resolve()}")
    print(f"Spec: {spec_out}")


if __name__ == "__main__":
    main()
