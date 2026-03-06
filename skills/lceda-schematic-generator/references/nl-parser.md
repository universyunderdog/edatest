# NL Parser and Rule Planner

The parser is deterministic and rule-driven. It does not call another LLM.

Script:

- `scripts/plan_circuit_from_requirement_rules.py`
- Legacy `scripts/plan_circuit_from_requirement.py` is deprecated and should not be used in new flows.

Input:

- Natural-language requirement text

Output:

- Strict `plan.json` with:
  - `title`
  - `blocks`
  - `components` (`ref,type,value,role`)
  - `nets` (`name, connections[{ref,pin}]`)
  - `assumptions`
  - `planner` (`rule_based`)

Rule behavior:

- Detects topology intent from requirement keywords and patterns.
- Applies schematic design rules to build explicit component chains and nets.
- Emits power rails (`VCC`, `GND`) and complete connectivity.
- Uses safe fallback topology when requirement is ambiguous.
- Outputs abstract component types that are designed to be resolved by the local catalog.
- Infers role-specific resistor values (for example LED current-limit, pull-up/down, base resistor, divider) and preserves explicit values from user requirement.

Current built-in topologies:

- LED indicator branches (`VCC -> switch(optional) -> resistor -> LED -> GND`)
- Resistor divider
- Pull-up
- Pull-down
- Basic MCU/transistor stage hints (when explicitly requested)

How to run:

```bash
python scripts/plan_circuit_from_requirement_rules.py \
  --requirement "Design a 4-channel LED indicator with button and 1k resistors" \
  --output plan.json \
  --mode rule
```

Pipeline integration:

- `scripts/requirement_to_schematic.py` accepts:
  - `--planner-mode rule|heuristic`
- Follow-up stage must resolve components from local catalog and then validate net/pin correctness before schematic generation.
- Legacy `auto|llm` mode values are accepted for compatibility and mapped to `rule`.
