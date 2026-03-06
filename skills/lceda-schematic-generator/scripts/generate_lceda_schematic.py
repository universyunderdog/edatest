#!/usr/bin/env python3
import argparse
import heapq
import json
import math
import shutil
import sys
from pathlib import Path


PIN_TOKEN_ALIASES = {
    "bjt_npn": {"B": ["B", "1"], "C": ["C", "2"], "E": ["E", "3"], "1": ["1", "B"], "2": ["2", "C"], "3": ["3", "E"]},
    "bjt_pnp": {"B": ["B", "1"], "C": ["C", "2"], "E": ["E", "3"], "1": ["1", "B"], "2": ["2", "C"], "3": ["3", "E"]},
    "mos_n": {"G": ["G", "1"], "D": ["D", "2"], "S": ["S", "3"], "1": ["1", "G"], "2": ["2", "D"], "3": ["3", "S"]},
    "mos_p": {"G": ["G", "1"], "D": ["D", "2"], "S": ["S", "3"], "1": ["1", "G"], "2": ["2", "D"], "3": ["3", "S"]},
}


def pin_token_candidates(component, pin_token):
    token = str(pin_token)
    ctype = component.get("type", "")
    mapping = PIN_TOKEN_ALIASES.get(ctype, {})
    candidates = mapping.get(token, mapping.get(token.upper(), [token]))
    if token not in candidates:
        candidates = [token] + candidates
    return candidates


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data):
    with path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def copy_if_exists(src: Path, dst: Path):
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def copy_project_skeleton(template_dir: Path, output_dir: Path):
    required_dirs = ["BLOB", "FONT", "FOOTPRINT", "INSTANCE", "PANEL", "PCB", "POUR", "SHEET", "SYMBOL"]
    project_file = "project.json"

    src_project = template_dir / project_file
    if not src_project.is_file():
        raise FileNotFoundError(f"Template missing {project_file}: {src_project}")
    shutil.copy2(src_project, output_dir / project_file)

    for d in required_dirs:
        src = template_dir / d
        dst = output_dir / d
        if src.exists() and src.is_dir():
            shutil.copytree(src, dst)
        else:
            dst.mkdir(parents=True, exist_ok=True)


def collect_required_device_uuids(spec: dict):
    out = set()
    for c in spec.get("components", []):
        dev = c.get("device_uuid")
        if dev:
            out.add(dev)
    return out


def discover_neighbor_projects(template_dir: Path):
    parent = template_dir.parent
    out = []
    for p in parent.iterdir():
        if not p.is_dir():
            continue
        if p.resolve() == template_dir.resolve():
            continue
        if (p / "project.json").is_file():
            out.append(p.resolve())
    return out


def merge_missing_devices(project: dict, output_dir: Path, required_devices: set, source_projects):
    devices = project.setdefault("devices", {})
    symbols = project.setdefault("symbols", {})
    footprints = project.setdefault("footprints", {})

    missing = sorted([d for d in required_devices if d not in devices])
    if not missing:
        return []

    source_cache = {}
    unresolved = []
    for dev_uuid in missing:
        imported = False
        for src_dir in source_projects:
            src_project_path = src_dir / "project.json"
            if not src_project_path.is_file():
                continue
            if src_dir not in source_cache:
                source_cache[src_dir] = load_json(src_project_path)
            src_project = source_cache[src_dir]
            src_devices = src_project.get("devices", {})
            if dev_uuid not in src_devices:
                continue

            dev = src_devices[dev_uuid]
            devices[dev_uuid] = dev

            attrs = dev.get("attributes", {})
            sym_uuid = attrs.get("Symbol")
            if sym_uuid and sym_uuid not in symbols:
                src_sym = src_project.get("symbols", {}).get(sym_uuid)
                if src_sym:
                    symbols[sym_uuid] = src_sym
                copy_if_exists(src_dir / "SYMBOL" / f"{sym_uuid}.esym", output_dir / "SYMBOL" / f"{sym_uuid}.esym")

            fp_uuid = attrs.get("Footprint")
            if fp_uuid and fp_uuid not in footprints:
                src_fp = src_project.get("footprints", {}).get(fp_uuid)
                if src_fp:
                    footprints[fp_uuid] = src_fp
                copy_if_exists(src_dir / "FOOTPRINT" / f"{fp_uuid}.efoo", output_dir / "FOOTPRINT" / f"{fp_uuid}.efoo")

            imported = True
            break

        if not imported:
            unresolved.append(dev_uuid)

    return unresolved


def next_eid(counter: dict):
    counter["value"] += 1
    return f"e{counter['value']}"


def next_style(counter: dict):
    counter["value"] += 1
    return f"st{counter['value']}"


def find_sheet_frame_refs(project: dict):
    # Find sheet symbol uuid (type 20) and its corresponding device uuid.
    sym_uuid = None
    for sid, s in project.get("symbols", {}).items():
        if s.get("type") == 20 or s.get("title") == "Sheet-Symbol_A4":
            sym_uuid = sid
            break

    dev_uuid = None
    if sym_uuid:
        for did, d in project.get("devices", {}).items():
            attrs = d.get("attributes", {})
            if attrs.get("Symbol") == sym_uuid:
                dev_uuid = did
                break

    return sym_uuid, dev_uuid


def normalize_rect(rect):
    x1, y1, x2, y2 = rect
    return [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]


def rotate_point(x, y, rotation):
    r = int(rotation) % 360
    if r == 0:
        return x, y
    if r == 90:
        return -y, x
    if r == 180:
        return -x, -y
    if r == 270:
        return y, -x
    return x, y


def points_to_rect(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def inflate_rect(rect, margin):
    x1, y1, x2, y2 = rect
    return [x1 - margin, y1 - margin, x2 + margin, y2 + margin]


def rects_overlap(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def parse_symbol_file(path: Path):
    bbox = [-10, -10, 10, 10]
    part_name = ""
    pins_by_id = {}
    pins = []
    pins_by_number = {}
    pins_by_name = {}
    origin_x = 0.0
    origin_y = 0.0

    def to_local(x, y):
        return float(x) - origin_x, float(y) - origin_y

    with path.open("r", encoding="utf-8") as f:
        for raw in f:
            s = raw.strip()
            if not s:
                continue
            rec = json.loads(s)
            kind = rec[0]
            if kind == "HEAD" and isinstance(rec[1], dict):
                origin_x = float(rec[1].get("originX", 0) or 0)
                origin_y = float(rec[1].get("originY", 0) or 0)
            if kind == "PART":
                part_name = rec[1] if len(rec) > 1 else ""
                if len(rec) > 2 and isinstance(rec[2], dict) and "BBOX" in rec[2]:
                    x1, y1, x2, y2 = rec[2]["BBOX"]
                    lx1, ly1 = to_local(x1, y1)
                    lx2, ly2 = to_local(x2, y2)
                    bbox = normalize_rect([lx1, ly1, lx2, ly2])
            elif kind == "PIN":
                pin_id = rec[1]
                px, py = to_local(rec[4], rec[5])
                p = {"id": pin_id, "x": px, "y": py, "number": "", "name": ""}
                pins_by_id[pin_id] = p
                pins.append(p)
            elif kind == "ATTR":
                parent = rec[2]
                if parent in pins_by_id:
                    key = rec[3]
                    val = str(rec[4])
                    if key == "NUMBER":
                        pins_by_id[parent]["number"] = val
                    elif key == "NAME":
                        pins_by_id[parent]["name"] = val

    for pin in pins_by_id.values():
        if pin["number"]:
            pins_by_number[pin["number"]] = pin
        if pin["name"]:
            pins_by_name[pin["name"]] = pin

    return {
        "bbox": bbox,
        "pins": pins,
        "pins_by_number": pins_by_number,
        "pins_by_name": pins_by_name,
        "part_name": part_name,
    }


def component_rect_world(component, symbol_info, margin):
    x = float(component["x"])
    y = float(component["y"])
    rot = int(component.get("rotation", 0))
    lx1, ly1, lx2, ly2 = symbol_info["bbox"]
    corners = [(lx1, ly1), (lx1, ly2), (lx2, ly1), (lx2, ly2)]
    world = []
    for cx, cy in corners:
        rx, ry = rotate_point(cx, cy, rot)
        world.append((x + rx, y + ry))
    rect = points_to_rect(world)
    return inflate_rect(rect, margin)


def component_body_rect_world(component, symbol_info):
    return component_rect_world(component, symbol_info, margin=0)


def parse_device_symbol_map(project):
    mapping = {}
    devices = project.get("devices", {})
    for dev_uuid, dev in devices.items():
        attrs = dev.get("attributes", {})
        sym_uuid = attrs.get("Symbol")
        if sym_uuid:
            mapping[dev_uuid] = sym_uuid
    return mapping


def ensure_component_geometry(components, symbol_by_device, symbol_cache, symbol_dir):
    for c in components:
        dev = c["device_uuid"]
        if dev not in symbol_by_device:
            raise ValueError(f"Device has no symbol mapping in project.json: {dev}")
        sym_uuid = symbol_by_device[dev]
        if sym_uuid not in symbol_cache:
            sym_path = symbol_dir / f"{sym_uuid}.esym"
            if not sym_path.is_file():
                raise FileNotFoundError(f"Symbol file not found: {sym_path}")
            symbol_cache[sym_uuid] = parse_symbol_file(sym_path)
        c["_symbol_uuid"] = sym_uuid
        c["_symbol"] = symbol_cache[sym_uuid]
        if "part_name" not in c or not c["part_name"]:
            c["part_name"] = c["_symbol"]["part_name"] or ""


def auto_place_components(components, margin, grid_step=40, start_x=200, start_y=200):
    placed = []
    x_cursor = start_x
    y_cursor = start_y
    row_height = 0

    for c in components:
        c["rotation"] = int(c.get("rotation", 0))

        if "x" in c and "y" in c and c["x"] is not None and c["y"] is not None:
            base_x = float(c["x"])
            base_y = float(c["y"])
        else:
            base_x = float(x_cursor)
            base_y = float(y_cursor)

        trial_x = base_x
        trial_y = base_y
        for _ in range(1000):
            c["x"] = trial_x
            c["y"] = trial_y
            rect = component_rect_world(c, c["_symbol"], margin)
            if all(not rects_overlap(rect, r) for r in placed):
                c["_rect"] = rect
                c["_body_rect"] = component_body_rect_world(c, c["_symbol"])
                placed.append(rect)
                break
            trial_x += grid_step
            if trial_x > 1150:
                trial_x = start_x
                trial_y += grid_step
        else:
            raise RuntimeError(f"Failed to place component without overlap: {c.get('designator', '?')}")

        width = c["_rect"][2] - c["_rect"][0]
        height = c["_rect"][3] - c["_rect"][1]
        row_height = max(row_height, height)
        x_cursor += max(grid_step, int(width + grid_step))
        if x_cursor > 1150:
            x_cursor = start_x
            y_cursor += max(grid_step, int(row_height + grid_step))
            row_height = 0


def pin_normal_local(symbol, pin):
    x1, y1, x2, y2 = symbol["bbox"]
    px, py = pin["x"], pin["y"]

    # Prefer edge based on whether pin anchor sits outside body bbox.
    if px < x1:
        return [-1, 0]
    if px > x2:
        return [1, 0]
    if py < y1:
        return [0, -1]
    if py > y2:
        return [0, 1]

    # Fallback for unusual symbols: pick nearest edge direction.
    d_left = abs(px - x1)
    d_right = abs(px - x2)
    d_top = abs(py - y1)
    d_bottom = abs(py - y2)
    m = min(d_left, d_right, d_top, d_bottom)
    if m == d_left:
        return [-1, 0]
    if m == d_right:
        return [1, 0]
    if m == d_top:
        return [0, -1]
    return [0, 1]


def resolve_component_pin(component, pin_token):
    symbol = component["_symbol"]
    pin = None
    for token in pin_token_candidates(component, pin_token):
        pin = symbol["pins_by_number"].get(token) or symbol["pins_by_name"].get(token)
        if pin:
            return pin
    if not pin:
        raise ValueError(
            f"Pin '{pin_token}' not found for {component.get('designator', '?')} ({component.get('device_uuid', '')})."
        )
    return pin


def get_component_pin_world(component, pin_token):
    pin = resolve_component_pin(component, pin_token)
    rx, ry = rotate_point(pin["x"], pin["y"], component.get("rotation", 0))
    return [component["x"] + rx, component["y"] + ry]


def get_component_pin_world_with_normal(component, pin_token):
    symbol = component["_symbol"]
    pin = resolve_component_pin(component, pin_token)
    wx, wy = get_component_pin_world(component, pin_token)
    nx, ny = pin_normal_local(symbol, pin)
    rnx, rny = rotate_point(nx, ny, component.get("rotation", 0))
    rnx = 1 if rnx > 0 else (-1 if rnx < 0 else 0)
    rny = 1 if rny > 0 else (-1 if rny < 0 else 0)
    return {
        "component": component,
        "pin": pin,
        "point": [int(round(wx)), int(round(wy))],
        "normal": [rnx, rny],
    }


def component_pin_keepout_rect(comp, pin, depth=22, half=4):
    symbol = comp["_symbol"]
    rot = comp.get("rotation", 0)
    wx, wy = get_component_pin_world(comp, pin.get("number") or pin.get("name"))
    nx, ny = pin_normal_local(symbol, pin)
    rnx, rny = rotate_point(nx, ny, rot)
    rnx = 1 if rnx > 0 else (-1 if rnx < 0 else 0)
    rny = 1 if rny > 0 else (-1 if rny < 0 else 0)
    x0, y0 = int(round(wx)), int(round(wy))
    x1, y1 = x0 + rnx * depth, y0 + rny * depth
    if x0 == x1:
        return [x0 - half, min(y0, y1) - 2, x0 + half, max(y0, y1) + 2]
    return [min(x0, x1) - 2, y0 - half, max(x0, x1) + 2, y0 + half]


def build_pin_keepouts(components, src_info, dst_info, depth=24, half=5):
    out = []
    for c in components:
        if c is not src_info["component"] and c is not dst_info["component"]:
            continue
        for p in c["_symbol"].get("pins", []):
            if c is src_info["component"] and p is src_info["pin"]:
                continue
            if c is dst_info["component"] and p is dst_info["pin"]:
                continue
            out.append(component_pin_keepout_rect(c, p, depth=depth, half=half))
    return out


def is_axis_aligned(seg):
    x1, y1, x2, y2 = seg
    return x1 == x2 or y1 == y2


def segment_intersects_rect(seg, rect):
    x1, y1, x2, y2 = seg
    rx1, ry1, rx2, ry2 = rect
    if x1 == x2:
        x = x1
        ymin, ymax = min(y1, y2), max(y1, y2)
        if rx1 <= x <= rx2 and not (ymax < ry1 or ymin > ry2):
            return True
    elif y1 == y2:
        y = y1
        xmin, xmax = min(x1, x2), max(x1, x2)
        if ry1 <= y <= ry2 and not (xmax < rx1 or xmin > rx2):
            return True
    return False


def segment_intersection(seg1, seg2):
    x1, y1, x2, y2 = seg1
    a1, b1, a2, b2 = seg2

    if x1 == x2 and a1 == a2:
        if x1 != a1:
            return None
        lo = max(min(y1, y2), min(b1, b2))
        hi = min(max(y1, y2), max(b1, b2))
        if lo <= hi:
            return (x1, lo)
        return None
    if y1 == y2 and b1 == b2:
        if y1 != b1:
            return None
        lo = max(min(x1, x2), min(a1, a2))
        hi = min(max(x1, x2), max(a1, a2))
        if lo <= hi:
            return (lo, y1)
        return None

    if x1 == x2 and b1 == b2:
        if min(a1, a2) <= x1 <= max(a1, a2) and min(y1, y2) <= b1 <= max(y1, y2):
            return (x1, b1)
    if y1 == y2 and a1 == a2:
        if min(x1, x2) <= a1 <= max(x1, x2) and min(b1, b2) <= y1 <= max(b1, b2):
            return (a1, y1)
    return None


def collinear_overlap(seg1, seg2):
    x1, y1, x2, y2 = seg1
    a1, b1, a2, b2 = seg2
    if x1 == x2 and a1 == a2 and x1 == a1:
        lo = max(min(y1, y2), min(b1, b2))
        hi = min(max(y1, y2), max(b1, b2))
        return lo <= hi
    if y1 == y2 and b1 == b2 and y1 == b1:
        lo = max(min(x1, x2), min(a1, a2))
        hi = min(max(x1, x2), max(a1, a2))
        return lo <= hi
    return False


def point_is_segment_endpoint(pt, seg):
    x, y = pt
    x1, y1, x2, y2 = seg
    return (x == x1 and y == y1) or (x == x2 and y == y2)


def path_to_segments(points):
    segs = []
    for i in range(len(points) - 1):
        x1, y1 = points[i]
        x2, y2 = points[i + 1]
        if x1 == x2 and y1 == y2:
            continue
        segs.append([x1, y1, x2, y2])
    return segs


def segments_to_points(segments):
    if not segments:
        return []
    pts = [(segments[0][0], segments[0][1])]
    for s in segments:
        pts.append((s[2], s[3]))
    return pts


def simplify_route_segments(segments):
    pts = segments_to_points(segments)
    if not pts:
        return []

    out = [pts[0]]
    for p in pts[1:]:
        out.append(p)
        while len(out) >= 3 and out[-1] == out[-3]:
            # Remove immediate backtracking A->B->A.
            out.pop()
            out.pop()

    out = simplify_points(out)
    return path_to_segments(out)


def simplify_points(points):
    if len(points) <= 2:
        return points
    out = [points[0]]
    for i in range(1, len(points) - 1):
        x0, y0 = out[-1]
        x1, y1 = points[i]
        x2, y2 = points[i + 1]
        if (x0 == x1 == x2) or (y0 == y1 == y2):
            continue
        out.append((x1, y1))
    out.append(points[-1])
    return out


def segment_is_legal(seg, obstacles, occupied_segments, net_name):
    for rect in obstacles:
        if segment_intersects_rect(seg, rect):
            return False
    for old in occupied_segments:
        if old["net"] == net_name:
            continue
        inter = segment_intersection(seg, old["seg"])
        if inter is None:
            continue
        # Different nets cannot share endpoints (creates unintended nodes/shorts).
        if point_is_segment_endpoint(inter, seg) or point_is_segment_endpoint(inter, old["seg"]):
            return False
        # In schematic drawing, perpendicular crossings are acceptable.
        # Disallow only collinear overlap to avoid visually merged wires.
        if collinear_overlap(seg, old["seg"]):
            return False
    return True


def segments_are_legal(segments, obstacles, occupied_segments, net_name):
    for seg in segments:
        if not segment_is_legal(seg, obstacles, occupied_segments, net_name):
            return False
    return True


def route_two_pin_channel(src, dst, channel_y, jog=0):
    sx, sy = int(round(src[0])), int(round(src[1]))
    dx, dy = int(round(dst[0])), int(round(dst[1]))
    if jog == 0:
        points = [(sx, sy), (sx, channel_y), (dx, channel_y), (dx, dy)]
    else:
        points = [
            (sx, sy),
            (sx + jog, sy),
            (sx + jog, channel_y),
            (dx + jog, channel_y),
            (dx + jog, dy),
            (dx, dy),
        ]
    return path_to_segments(simplify_points(points))


def outward_stub(point, normal, length=20):
    px, py = int(round(point[0])), int(round(point[1]))
    nx, ny = normal
    return [px, py], [px + nx * length, py + ny * length]


def pin_interior_keepout_rect(point, normal, depth=16, half=5):
    px, py = int(round(point[0])), int(round(point[1]))
    nx, ny = normal
    if nx < 0:
        return [px, py - half, px + depth, py + half]
    if nx > 0:
        return [px - depth, py - half, px, py + half]
    if ny < 0:
        return [px - half, py, px + half, py + depth]
    return [px - half, py - depth, px + half, py]


def route_path(start, end, obstacles, occupied_segments, net_name, step=10, max_nodes=40000):
    sx, sy = int(round(start[0] / step)) * step, int(round(start[1] / step)) * step
    ex, ey = int(round(end[0] / step)) * step, int(round(end[1] / step)) * step
    start_node = (sx, sy)
    end_node = (ex, ey)

    xs = [sx, ex]
    ys = [sy, ey]
    for r in obstacles:
        xs.extend([int(r[0]), int(r[2])])
        ys.extend([int(r[1]), int(r[3])])
    pad = 8 * step
    min_x, max_x = min(xs) - pad, max(xs) + pad
    min_y, max_y = min(ys) - pad, max(ys) + pad

    dirs = [(step, 0), (-step, 0), (0, step), (0, -step)]

    def h(node):
        return abs(node[0] - ex) + abs(node[1] - ey)

    open_heap = []
    # heap item: (f, g, x, y, dirx, diry)
    heapq.heappush(open_heap, (h(start_node), 0, sx, sy, 0, 0))
    best_g = {(sx, sy, 0, 0): 0}
    parent = {}
    visited = 0

    while open_heap:
        _, g, x, y, pdx, pdy = heapq.heappop(open_heap)
        visited += 1
        if visited > max_nodes:
            break

        if (x, y) == end_node:
            # Reconstruct with direction-state key.
            key = (x, y, pdx, pdy)
            points = [(x, y)]
            while key in parent:
                key = parent[key]
                points.append((key[0], key[1]))
            points.reverse()
            points = simplify_points(points)
            return path_to_segments(points)

        for dx, dy in dirs:
            nx, ny = x + dx, y + dy
            if nx < min_x or nx > max_x or ny < min_y or ny > max_y:
                continue
            seg = [x, y, nx, ny]
            if not segment_is_legal(seg, obstacles, occupied_segments, net_name):
                continue

            turn_penalty = 0
            if (pdx, pdy) != (0, 0) and (dx, dy) != (pdx, pdy):
                turn_penalty = step // 2
            ng = g + step + turn_penalty
            nkey = (nx, ny, dx, dy)
            if ng >= best_g.get(nkey, math.inf):
                continue
            best_g[nkey] = ng
            parent[nkey] = (x, y, pdx, pdy)
            nf = ng + h((nx, ny))
            heapq.heappush(open_heap, (nf, ng, nx, ny, dx, dy))

    raise RuntimeError(f"Unable to route net {net_name} from {start} to {end} without conflict.")


def pin_stubs_to_grid(start, end, step):
    sx_exact, sy_exact = int(round(start[0])), int(round(start[1]))
    ex_exact, ey_exact = int(round(end[0])), int(round(end[1]))
    sx_grid, sy_grid = int(round(sx_exact / step)) * step, int(round(sy_exact / step)) * step
    ex_grid, ey_grid = int(round(ex_exact / step)) * step, int(round(ey_exact / step)) * step

    start_stub = []
    if (sx_exact, sy_exact) != (sx_grid, sy_grid):
        start_stub = path_to_segments([(sx_exact, sy_exact), (sx_grid, sy_exact), (sx_grid, sy_grid)])

    end_stub = []
    if (ex_exact, ey_exact) != (ex_grid, ey_grid):
        end_stub = path_to_segments([(ex_grid, ey_grid), (ex_exact, ey_grid), (ex_exact, ey_exact)])
    return (sx_grid, sy_grid), (ex_grid, ey_grid), start_stub, end_stub


def auto_route_wires(spec, components):
    components_by_designator = {c["designator"]: c for c in components}
    occupied = []
    wires = list(spec.get("wires", []))

    for w in wires:
        net = w.get("net", "")
        for s in w.get("segments", []):
            occupied.append({"net": net, "seg": s})

    nets = list(spec.get("nets", []))
    def net_priority(n):
        name = n.get("name", "")
        cnt = len(n.get("connections", []))
        is_power = name in {"VCC", "GND"}
        # Two-pin signal nets first, then other signal nets, power nets last.
        return (1 if is_power else 0, 0 if cnt == 2 else 1, name)
    nets.sort(key=net_priority)
    top_lane_base = int(min(c["_body_rect"][1] for c in components) - 35)
    bottom_lane_base = int(max(c["_body_rect"][3] for c in components) + 35)
    signal_lane_index = 0

    for net in nets:
        name = net["name"]
        conns = net.get("connections", [])
        if len(conns) < 2:
            continue

        pin_infos = []
        points = []
        comps = []
        for c in conns:
            designator = c["component"]
            pin = c["pin"]
            comp = components_by_designator.get(designator)
            if comp is None:
                raise ValueError(f"Unknown component in net {name}: {designator}")
            info = get_component_pin_world_with_normal(comp, pin)
            pin_infos.append(info)
            points.append(info["point"])
            comps.append(comp)

        # For two-point nets, prefer a clean channel route first.
        if len(points) == 2:
            src = points[0]
            dst = points[1]
            src_comp = comps[0]
            dst_comp = comps[1]
            obstacles = [
                inflate_rect(c["_body_rect"], 4)
                for c in components
                if c is not src_comp and c is not dst_comp
            ]
            keepout_depth = 24
            keepout_half = 5
            stub_len = 10 if name in {"VCC", "GND"} else 20
            if name not in {"VCC", "GND"}:
                obstacles.extend(build_pin_keepouts(components, pin_infos[0], pin_infos[1], depth=keepout_depth, half=keepout_half))
            interior_depth = 8 if name in {"VCC", "GND"} else 10
            interior_half = 4 if name in {"VCC", "GND"} else 3
            obstacles.append(pin_interior_keepout_rect(pin_infos[0]["point"], pin_infos[0]["normal"], depth=interior_depth, half=interior_half))
            if name == "VCC":
                channel_candidates = [top_lane_base, top_lane_base - 20]
            elif name == "GND":
                channel_candidates = [bottom_lane_base, bottom_lane_base + 20]
            else:
                sy = int(round(src[1]))
                dy = int(round(dst[1]))
                mid = int(round((sy + dy) / 2))
                channel_candidates = [
                    mid,
                    sy,
                    dy,
                    min(sy, dy) - 30,
                    max(sy, dy) + 30,
                ]

            chosen = None
            jog = 0
            if name not in {"VCC", "GND"}:
                # Separate adjacent signal pins when y is identical.
                if int(round(src[1])) == int(round(dst[1])):
                    jog = -20 - signal_lane_index * 8 if dst[0] >= src[0] else 20 + signal_lane_index * 8

            for ch in channel_candidates:
                s0, s1 = outward_stub(src, pin_infos[0]["normal"], length=stub_len)
                d0, d1 = outward_stub(dst, pin_infos[1]["normal"], length=stub_len)
                core = route_two_pin_channel(s1, d1, ch, jog=jog)
                cand = path_to_segments([tuple(s0), tuple(s1)]) + core + path_to_segments([tuple(d1), tuple(d0)])
                cand = simplify_route_segments(cand)
                if segments_are_legal(cand, obstacles, occupied, name):
                    chosen = cand
                    break

            if chosen is not None:
                wires.append({"segments": chosen, "net": name})
                for s in chosen:
                    occupied.append({"net": name, "seg": s})
                if name not in {"VCC", "GND"}:
                    signal_lane_index += 1
                continue

        # Route a multi-pin net incrementally (nearest-next), which is more robust
        # than repeatedly routing from a fixed star center.
        unrouted = list(range(1, len(points)))
        src = points[0]
        src_comp = comps[0]
        src_idx = 0
        while unrouted:
            pick = min(unrouted, key=lambda i: abs(points[i][0] - src[0]) + abs(points[i][1] - src[1]))
            unrouted.remove(pick)
            dst = points[pick]
            dst_comp = comps[pick]

            # Keepout uses inflated bodies, but exclude source/destination components
            # so wires can leave/enter from their pins.
            obstacles = [
                inflate_rect(c["_body_rect"], 4)
                for c in components
                if c is not src_comp and c is not dst_comp
            ]
            src_info = pin_infos[src_idx]
            dst_info = pin_infos[pick]
            keepout_depth = 24
            keepout_half = 5
            stub_len = 10 if name in {"VCC", "GND"} else 20
            if name not in {"VCC", "GND"}:
                obstacles.extend(build_pin_keepouts(components, src_info, dst_info, depth=keepout_depth, half=keepout_half))
            interior_depth = 8 if name in {"VCC", "GND"} else 10
            interior_half = 4 if name in {"VCC", "GND"} else 3
            obstacles.append(pin_interior_keepout_rect(src_info["point"], src_info["normal"], depth=interior_depth, half=interior_half))

            try:
                step = 5
                s0, s1 = outward_stub(src, src_info["normal"], length=stub_len)
                d0, d1 = outward_stub(dst, dst_info["normal"], length=stub_len)
                src_grid, dst_grid, src_stub, dst_stub = pin_stubs_to_grid(s1, d1, step)
                src_stub = path_to_segments([tuple(s0), tuple(s1)]) + src_stub
                dst_stub = dst_stub + path_to_segments([tuple(d1), tuple(d0)])
                core = route_path(src_grid, dst_grid, obstacles, occupied, name, step=step)
                segs = src_stub + core + dst_stub
                segs = simplify_route_segments(segs)
                if not segments_are_legal(segs, obstacles, occupied, name):
                    raise RuntimeError("generated path violates obstacles")
            except RuntimeError:
                # Fallback with basic legality checks to avoid obvious shorts through bodies.
                s0, s1 = outward_stub(src, src_info["normal"], length=stub_len)
                d0, d1 = outward_stub(dst, dst_info["normal"], length=stub_len)
                sx, sy = int(round(s1[0])), int(round(s1[1]))
                dx, dy = int(round(d1[0])), int(round(d1[1]))
                top_detour = min(sy, dy) - 80
                bottom_detour = max(sy, dy) + 80
                candidates = [
                    path_to_segments([(sx, sy), (sx, dy), (dx, dy)]),  # vertical then horizontal
                    path_to_segments([(sx, sy), (dx, sy), (dx, dy)]),  # horizontal then vertical
                    path_to_segments([(sx, sy), (sx, top_detour), (dx, top_detour), (dx, dy)]),
                    path_to_segments([(sx, sy), (sx, bottom_detour), (dx, bottom_detour), (dx, dy)]),
                ]
                chosen = None
                for cand in candidates:
                    ok = True
                    for s in cand:
                        if not segment_is_legal(s, obstacles, occupied, name):
                            ok = False
                            break
                    if ok:
                        chosen = cand
                        break
                if chosen is not None:
                    chosen = path_to_segments([tuple(s0), tuple(s1)]) + chosen + path_to_segments([tuple(d1), tuple(d0)])
                    chosen = simplify_route_segments(chosen)
                if chosen is None:
                    # Last resort: keep clear of component bodies, but allow crossing
                    # existing nets to avoid hard failure on dense layouts.
                    for cand in candidates:
                        if all(not any(segment_intersects_rect(s, r) for r in obstacles) for s in cand):
                            chosen = path_to_segments([tuple(s0), tuple(s1)]) + cand + path_to_segments([tuple(d1), tuple(d0)])
                            chosen = simplify_route_segments(chosen)
                            break
                if chosen is None:
                    raise RuntimeError(
                        f"Unable to route net '{name}' between {src_comp.get('designator')} and {dst_comp.get('designator')} without crossing obstacles."
                    )
                segs = chosen
            wires.append({"segments": segs, "net": name})
            for s in segs:
                occupied.append({"net": name, "seg": s})

            src = dst
            src_comp = dst_comp
            src_idx = pick

    spec["wires"] = wires


def build_esch(spec: dict, sheet_symbol_uuid=None, sheet_device_uuid=None):
    e_counter = {"value": 0}
    st_counter = {"value": 0}
    lines = []

    lines.append(["DOCTYPE", "SCH", "1.1"])
    lines.append(["HEAD", {"originX": 0, "originY": 0, "version": "2.0.30.c8ab9c77", "maxId": 0}])

    st_title = next_style(st_counter)
    lines.append(["FONTSTYLE", st_title, None, None, None, 20, None, None, None, None, 1, 1])

    st_name = next_style(st_counter)
    lines.append(["FONTSTYLE", st_name, None, None, None, 10, None, None, None, None, 1, 0])
    st_hidden = next_style(st_counter)
    lines.append(["FONTSTYLE", st_hidden, None, None, None, 10, None, None, None, None, 0, 0])
    st_wire = next_style(st_counter)
    lines.append(["LINESTYLE", st_wire, None, None, "none", None])

    # Inject sheet frame component to keep import parser satisfied.
    if sheet_symbol_uuid and sheet_device_uuid:
        frame_comp = next_eid(e_counter)
        lines.append(["COMPONENT", frame_comp, "", 0, 0, 0, 0, {}, 0])
        frame_attr = next_eid(e_counter)
        lines.append(["ATTR", frame_attr, frame_comp, "Symbol", sheet_symbol_uuid, 0, 0, 2506, -116, 0, st_title, 0])
        frame_attr = next_eid(e_counter)
        lines.append(["ATTR", frame_attr, frame_comp, "Device", sheet_device_uuid, 0, 0, None, None, 0, st_hidden, 0])
        frame_attr = next_eid(e_counter)
        lines.append(["ATTR", frame_attr, frame_comp, "@Page Name", spec.get("sheet_name", "P1"), 0, 0, None, None, 0, st_hidden, 0])

    for idx, c in enumerate(spec.get("components", []), start=1):
        part_name = c["part_name"]
        device_uuid = c["device_uuid"]
        x = c["x"]
        y = c["y"]
        rotation = int(c.get("rotation", 0))
        designator = c["designator"]
        name_value = c.get("name", "")
        unique_id = c.get("unique_id", f"auto{idx}")
        suppress_designator = bool(c.get("suppress_designator", False))
        suppress_name = bool(c.get("suppress_name", False))

        comp_id = next_eid(e_counter)
        lines.append(["COMPONENT", comp_id, part_name, x, y, rotation, 0, {}, 0])

        if not suppress_designator:
            attr_id = next_eid(e_counter)
            lines.append(["ATTR", attr_id, comp_id, "Designator", designator, 0, 1, x - 10, y + 10, 0, st_name, 0])

        if (name_value is not None) and (not suppress_name):
            attr_id = next_eid(e_counter)
            lines.append(["ATTR", attr_id, comp_id, "Name", name_value, 0, 1, x - 10, y - 10, 0, st_name, 0])

        attr_id = next_eid(e_counter)
        lines.append(["ATTR", attr_id, comp_id, "Device", device_uuid, 0, 0, None, None, 0, st_hidden, 0])

        attr_id = next_eid(e_counter)
        lines.append(["ATTR", attr_id, comp_id, "Unique ID", unique_id, 0, 0, None, None, 0, st_hidden, 0])

    for w in spec.get("wires", []):
        wire_id = next_eid(e_counter)
        segments = w["segments"]
        lines.append(["WIRE", wire_id, segments, st_wire, 0])
        net = w.get("net")
        if net:
            x1, y1, x2, y2 = segments[0]
            ax = (x1 + x2) / 2
            ay = (y1 + y2) / 2
            attr_id = next_eid(e_counter)
            lines.append(["ATTR", attr_id, wire_id, "NET", net, 0, 0, ax, ay, 0, st_name, 0])

    lines[1][1]["maxId"] = e_counter["value"]
    return lines


def write_esch(path: Path, lines):
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for line in lines:
            f.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
            f.write("\n")


def pick_sheet_uuid(project: dict, sheet_dir_uuid_arg: str, schematic_uuid: str):
    if sheet_dir_uuid_arg:
        return sheet_dir_uuid_arg
    sheets = project["schematics"][schematic_uuid]["sheets"]
    if not sheets:
        raise ValueError("Template project has no sheets.")
    sheet_uuid = sheets[0].get("uuid")
    if not sheet_uuid:
        raise ValueError("Template sheet entry has no uuid.")
    return sheet_uuid


def main():
    parser = argparse.ArgumentParser(description="Generate LCSC/EDA schematic project from template + JSON spec.")
    parser.add_argument("--template", required=True, help="Template project directory.")
    parser.add_argument("--output", required=True, help="Output project directory.")
    parser.add_argument("--spec", required=True, help="JSON spec path.")
    parser.add_argument("--sheet-dir-uuid", default="", help="Override SHEET/<uuid> directory name.")
    parser.add_argument("--placement-margin", type=float, default=30.0, help="Clearance margin around symbols.")
    parser.add_argument(
        "--device-source-project",
        action="append",
        default=[],
        help="Additional project folder used to import missing devices/symbols/footprints by device_uuid.",
    )
    parser.add_argument(
        "--no-auto-device-source",
        action="store_true",
        help="Disable auto-scan of neighbor projects for missing device UUIDs.",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite output directory if it exists.")
    args = parser.parse_args()

    template_dir = Path(args.template).resolve()
    output_dir = Path(args.output).resolve()
    spec_path = Path(args.spec).resolve()

    if not template_dir.is_dir():
        raise FileNotFoundError(f"Template not found: {template_dir}")
    if not spec_path.is_file():
        raise FileNotFoundError(f"Spec not found: {spec_path}")

    if output_dir.exists():
        if not args.force:
            raise FileExistsError(f"Output exists: {output_dir}. Use --force to overwrite.")
        shutil.rmtree(output_dir)

    output_dir.mkdir(parents=True, exist_ok=True)
    copy_project_skeleton(template_dir, output_dir)

    project_path = output_dir / "project.json"
    project = load_json(project_path)
    spec = load_json(spec_path)

    if not project.get("schematics"):
        raise ValueError("Template project.json has no schematics.")

    schematic_uuid = next(iter(project["schematics"].keys()))
    sheet_dir_uuid = pick_sheet_uuid(project, args.sheet_dir_uuid, schematic_uuid)
    sheet_id = project["schematics"][schematic_uuid]["sheets"][0]["id"]

    if spec.get("project_title"):
        title = spec["project_title"]
        project["config"]["title"] = title
        project["schematics"][schematic_uuid]["name"] = title

    if spec.get("sheet_name"):
        project["schematics"][schematic_uuid]["sheets"][0]["name"] = spec["sheet_name"]

    if spec.get("sheet_uuid"):
        sheet_dir_uuid = spec["sheet_uuid"]
        project["schematics"][schematic_uuid]["sheets"][0]["uuid"] = sheet_dir_uuid

    # Ensure all device UUIDs from spec can be resolved in project.json.devices.
    required_devices = collect_required_device_uuids(spec)
    source_projects = [Path(p).resolve() for p in args.device_source_project]
    if not args.no_auto_device_source:
        for p in discover_neighbor_projects(template_dir):
            if p not in source_projects:
                source_projects.append(p)
    unresolved_devices = merge_missing_devices(project, output_dir, required_devices, source_projects)
    if unresolved_devices:
        raise ValueError(
            "Missing device UUIDs in template and source projects: "
            + ", ".join(unresolved_devices)
            + ". Provide --device-source-project with projects containing these devices."
        )

    save_json(project_path, project)

    device_to_symbol = parse_device_symbol_map(project)
    symbol_cache = {}
    components = spec.get("components", [])
    if not components:
        raise ValueError("Spec requires at least one component.")

    ensure_component_geometry(components, device_to_symbol, symbol_cache, output_dir / "SYMBOL")
    auto_place_components(components, margin=args.placement_margin)
    auto_route_wires(spec, components)

    sheet_symbol_uuid, sheet_device_uuid = find_sheet_frame_refs(project)
    esch_lines = build_esch(spec, sheet_symbol_uuid=sheet_symbol_uuid, sheet_device_uuid=sheet_device_uuid)

    # Keep a single canonical sheet path matching known-good imports.
    # Use SHEET/<schematic_uuid>/<id>.esch.
    primary_sheet_dir = output_dir / "SHEET" / schematic_uuid
    primary_sheet_dir.mkdir(parents=True, exist_ok=True)
    primary_sheet_file = primary_sheet_dir / f"{sheet_id}.esch"
    write_esch(primary_sheet_file, esch_lines)

    print(f"Generated project: {output_dir}")
    print(f"Primary sheet file: {primary_sheet_file}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
