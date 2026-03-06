---
name: lceda-schematic-generator
description: Generate editable LCSC schematic project folders by reusing a known-good template and writing project.json plus SHEET/*.esch objects. Use when you need AI-assisted schematic generation without an official API, including component placement, net wiring, and import-ready files.
---

# Lceda Schematic Generator

## Overview

Run a multi-stage rule-driven EDA flow:
1. Requirement understanding and circuit planning
2. Component search/resolution against a local catalog (catalog-first)
3. Connectivity validation (pin legality + net sanity checks)
4. Structured spec generation and schematic output

## Workflow

1. Convert natural language requirement into a planned circuit graph:
`scripts/plan_circuit_from_requirement_rules.py`
2. Resolve planned component types using local catalog:
`scripts/resolve_components_from_catalog.py`
3. Validate resolved netlist:
`scripts/validate_resolved_plan.py`
4. Convert resolved plan to generator spec:
`scripts/resolved_plan_to_spec.py`
5. Generate output project:
`scripts/generate_lceda_schematic.py`
  - If template lacks some required `device_uuid`, generator auto-scans sibling projects and imports matching `devices/symbols/footprints`.
  - You can also pass explicit source projects via `--device-source-project`.

## Commands

```bash
python scripts/requirement_to_schematic.py \
  --requirement "Design a 4-channel LED indicator with 1k resistors" \
  --template "H:/path/to/template-project" \
  --output "H:/path/to/output-project" \
  --force
```

Use output paths outside the template tree to avoid recursive copies.

Manual staged run:

```bash
python scripts/plan_circuit_from_requirement_rules.py --requirement "..." --output "plan.json"
python scripts/resolve_components_from_catalog.py --plan "plan.json" --catalog "references/default-component-catalog.json" --output "resolved.json"
python scripts/validate_resolved_plan.py --resolved "resolved.json" --catalog "references/default-component-catalog.json" --output "validate.json" --strict
python scripts/resolved_plan_to_spec.py --resolved "resolved.json" --output "spec.json"
python scripts/generate_lceda_schematic.py --template "..." --output "..." --spec "spec.json" --force
```

## References

- Spec schema: [references/spec-schema.md](references/spec-schema.md)
- Example spec: [references/example-spec.json](references/example-spec.json)
- Planning flow details: [references/planning-flow.md](references/planning-flow.md)
- NL parser rules: [references/nl-parser.md](references/nl-parser.md)
- Default catalog: [references/default-component-catalog.json](references/default-component-catalog.json)

## Implementation Notes

1. Preserve template `SYMBOL/` and `project.json.devices` UUID consistency unless new library objects are requested.
2. Emit `.esch` as one JSON array per line.
3. Keep `HEAD.maxId` equal to the largest numeric `eNNN` id.
4. Prefer explicit `NET` labels for power nets such as `VCC` and `GND`.
5. For schematic-only output, keep `devices[*].attributes.Footprint` empty.
6. Use `PART.BBOX` and `PIN` from `.esym` for collision-aware placement and routing anchors.
7. Keep planning and catalog resolution independent so catalog access can later be swapped to LCSC API queries.
8. Planning stage should remain deterministic and directly follow schematic design rules; avoid second-pass LLM interpretation.
9. Use local catalog as source of truth for symbol/type/pins; keep explicitly requested values (for example `1K`) as component value overrides.
10. Treat `pin_descriptions` in `references/default-component-catalog.json` as guidance for pin role selection (for example MCU I2C/GPIO choice), not as hardcoded fixed templates.
10. Always run connectivity validation before schematic generation; fail fast on hard net/pin errors.
11. Template compatibility matters: required `device_uuid` must exist in project devices; when missing, import from local source projects before placing components.
12. Auto-routing should prioritize clean orthogonal signal channels and dedicated power trunks; never accept a fallback route that crosses component bodies.
13. Wire endpoints must land exactly on component pin anchors (symbol pin number/name), not only visually near pins.
