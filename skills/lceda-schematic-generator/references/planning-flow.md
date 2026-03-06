# Planning Flow

This skill now follows a five-stage flow.

1. Requirement to circuit plan

- Script: `scripts/plan_circuit_from_requirement_rules.py`
- Input: natural language requirement
- Output: `plan.json`
- Output includes:
  - `blocks`: planned functional blocks
  - `components`: type-level components (not yet UUID-bound)
  - `nets`: pin-level logical connections
  - `assumptions`: design assumptions and unresolved capability notes
  - `planner`: `rule_based`
- Planner method:
  - Deterministic parser and rule engine
  - No secondary LLM call for requirement understanding
  - Role-based resistor inference instead of a single global default value

2. Plan to component resolution

- Script: `scripts/resolve_components_from_catalog.py`
- Input: `plan.json` + component catalog
- Output: `resolved.json`
- Behavior:
  - If a type exists in catalog, bind `device_uuid`
  - Catalog is source of truth for symbol and legal pin set; explicit requirement values may override default display value
  - Support alias matching (for example `switch_4pin` -> `switch_2pin`, `header_1x1` -> `connector_1p`)
  - If missing, report in `unresolved`
  - Optional placeholder mapping to keep schematic generation unblocked

3. Connectivity validation

- Script: `scripts/validate_resolved_plan.py`
- Input: `resolved.json` + component catalog
- Output: `validate.json`
- Checks:
  - Netlist references must point to existing components
  - Connected pin names/numbers must be legal for the resolved component type
  - Basic connectivity sanity checks (too-few net points, weakly connected devices)
- Pipeline behavior:
  - Default strict mode in end-to-end pipeline to fail fast on hard errors

4. Resolved plan to generator spec

- Script: `scripts/resolved_plan_to_spec.py`
- Input: `resolved.json`
- Output: `spec.json`
- Converts `ref/pin` graph into generator-compatible `components + nets`

5. Spec to schematic project

- Script: `scripts/generate_lceda_schematic.py`
- Input: template project + `spec.json`
- Output: import-ready LCSC project folder
- Behavior:
  - Verifies all `spec.components[].device_uuid` exist in `project.json.devices`
  - Auto-imports missing `device/symbol/footprint` from local source projects when available
  - Writes canonical sheet file at `SHEET/<schematic_uuid>/<id>.esch`
  - Routes two-pin signal nets with channel-based orthogonal routing (cleaner I2C/SPI style lines)
  - Routes multi-point power nets (`VCC/GND`) through dedicated trunk channels
  - Enforces exact wire endpoints on symbol pin anchors (no near-miss endpoints)
  - Emits NET attributes for all nets including `VCC/GND` for explicit net readability

Future API integration point:

- Replace local catalog lookup in stage 2 with remote API search and ranking.
