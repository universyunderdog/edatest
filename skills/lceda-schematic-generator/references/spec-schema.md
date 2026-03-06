# Spec Schema

Provide a JSON file with this structure:

```json
{
  "project_title": "Schematic1-Auto",
  "sheet_name": "P1",
  "sheet_uuid": "optional-32hex-uuid-for-project-json",
  "components": [
    {
      "part_name": "电阻.1",
      "device_uuid": "749c80bdc78545a18163c01329e28036",
      "x": 575,
      "y": 575,
      "rotation": 0,
      "designator": "R1",
      "name": "={Value}",
      "unique_id": "auto1"
    }
  ],
  "nets": [
    {
      "name": "SIG1",
      "connections": [
        {"component": "R1", "pin": "1"},
        {"component": "LED1", "pin": "2"}
      ]
    }
  ],
  "wires": [
    {
      "segments": [[625, 720, 585, 720]],
      "net": "VCC"
    }
  ]
}
```

Field notes:

- `project_title`: updates `project.json.config.title` and schematic display name.
- `sheet_name`: used in `project.json.schematics[*].sheets[0].name`.
- `sheet_uuid`: optional; when omitted, generator keeps template sheet directory UUID.
- `components[].part_name`: symbol part name used by `COMPONENT`.
- `components[].device_uuid`: must exist in template `project.json.devices`.
- `components[].x/y`: placement coordinates in schematic space.
- `components[].x/y`: optional placement coordinates. Missing coordinates are auto-placed. Coordinates that collide will be shifted automatically.
- `components[].rotation`: optional integer, defaults to `0`.
- `components[].designator`: shown on schematic.
- `components[].name`: optional component label (`Name` attribute).
- `components[].unique_id`: optional stable identifier. Auto-generated if absent.
- `nets[]`: optional auto-routing input. Route from symbol pin to symbol pin using `component + pin`.
- `nets[].connections[].pin`: pin number or pin name from `.esym`.
- `wires[].segments`: list of wire segments `[[x1,y1,x2,y2], ...]`.
- `wires[].net`: optional net label attached to the wire object.

Auto-routing rules:

- Use symbol `PART.BBOX` + rotation + placement to define occupied areas.
- Avoid routing through other component boxes.
- Avoid crossing existing wires with a different net name.
