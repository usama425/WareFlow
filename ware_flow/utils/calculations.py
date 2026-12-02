"""Pure warehouse arithmetic: routes, stock allocation, putaway suggestions, cartons, velocity classes, counting
and replenishment. Nothing here touches the database, so all of it is unit tested on its own.

Geometry: aisles run front to back along y, one every `aisle_pitch` metres along x. Bays are numbered from the
front. The front cross aisle is at y = 0, the back one at y = aisle length. The dock sits in front (y <= 0).
"""

import math
from datetime import date, datetime

INF = float("inf")
EPS = 1e-9

# location types that hold stock to pick from, best first
PICK_TYPE_RANK = {"Pick Face": 0, "Storage": 1, "Bulk": 2}
STORAGE_TYPES = ("Storage", "Pick Face", "Bulk")


# ---------------------------------------------------------------- location codes and positions
def aisle_index(aisle) -> int:
	"""A -> 0, B -> 1, Z -> 25, AA -> 26; numeric aisles are 1-based (1 -> 0, "03" -> 2)."""
	text = str(aisle or "").strip().upper()
	if not text:
		return 0
	if text.isdigit():
		return max(int(text) - 1, 0)
	letters = "".join(ch for ch in text if "A" <= ch <= "Z")
	if not letters:
		return 0
	value = 0
	for ch in letters:
		value = value * 26 + (ord(ch) - 64)
	return value - 1


def location_xy(aisle, bay, aisle_pitch: float = 3.0, bay_width: float = 1.2) -> tuple[float, float]:
	"""Where a picker stands for a location: on the aisle's centre line, level with the middle of the bay."""
	x = aisle_index(aisle) * (aisle_pitch or 3.0)
	y = (max(int(bay or 1), 1) - 0.5) * (bay_width or 1.2)
	return round(x, 3), round(y, 3)


def build_location_code(warehouse_code: str, aisle=None, bay=None, level=None, position=None) -> str:
	"""DC1-A-01-2 (aisle A, bay 1, level 2), with -3 for a position within the level."""
	parts = [str(warehouse_code or "").strip().upper()]
	if aisle not in (None, ""):
		parts.append(str(aisle).strip().upper())
	if bay not in (None, "", 0):
		parts.append(f"{int(bay):02d}")
	if level not in (None, "", 0):
		parts.append(str(int(level)))
	if position not in (None, "", 0):
		parts.append(str(int(position)))
	return "-".join(p for p in parts if p)


def walk_sequence(aisle, bay, level=None, position=None) -> int:
	"""A sortable walking order when a location has no explicit sequence: aisle, then bay, then level."""
	return aisle_index(aisle) * 100000 + int(bay or 0) * 100 + int(level or 0) * 10 + int(position or 0)


# ---------------------------------------------------------------- walking distance and routes
def walk_distance(
	a, b, aisle_length: float = 30.0, back_cross_aisle: bool = True, tol: float = 0.05
) -> float:
	"""Metres walked between two points, using the aisles and the cross aisles.

	Inside one aisle it is the distance along the aisle. Otherwise the picker walks to a cross aisle (the front,
	or the back when there is one), across, and into the other aisle: whichever is shorter.
	"""
	(ax, ay), (bx, by) = a, b
	if abs(ax - bx) <= tol and ay >= 0 and by >= 0:
		return abs(ay - by)
	across = abs(ax - bx)
	via_front = abs(ay) + abs(by)
	via_back = INF
	if back_cross_aisle and ay >= 0 and by >= 0 and aisle_length:
		via_back = (aisle_length - ay) + (aisle_length - by)
	return across + min(via_front, via_back)


def route_length(points: list, start, end=None, dist=None) -> float:
	dist = dist or walk_distance
	total, here = 0.0, start
	for p in points:
		total += dist(here, p)
		here = p
	if end is not None and points:
		total += dist(here, end)
	return total


def nearest_neighbour(points: list, start, dist=None) -> list[int]:
	"""Indexes of `points` in nearest-neighbour order from `start`."""
	dist = dist or walk_distance
	left = list(range(len(points)))
	order, here = [], start
	while left:
		best = min(left, key=lambda i: (dist(here, points[i]), i))
		order.append(best)
		left.remove(best)
		here = points[best]
	return order


def two_opt(order: list[int], points: list, start, end=None, dist=None, max_passes: int = 50) -> list[int]:
	"""Improve a route by reversing stretches of it while that makes it shorter (2-opt).

	Walking distance is symmetric, so reversing stops i..j only changes the two edges at its ends: each move is
	judged in constant time and a pass costs O(n²).
	"""
	dist = dist or walk_distance
	route = list(order)
	n = len(route)
	if n < 2:
		return route
	for _ in range(max_passes):
		improved = False
		for i in range(n - 1):
			before_i = start if i == 0 else points[route[i - 1]]
			for j in range(i + 1, n):
				first, last = points[route[i]], points[route[j]]
				after_j = end if j == n - 1 else points[route[j + 1]]
				old = dist(before_i, first) + (dist(last, after_j) if after_j is not None else 0.0)
				new = dist(before_i, last) + (dist(first, after_j) if after_j is not None else 0.0)
				if new < old - EPS:
					route[i : j + 1] = route[i : j + 1][::-1]
					improved = True
		if not improved:
			break
	return route


def s_shape(points: list, start, tol: float = 0.05) -> list[int]:
	"""Indexes in S-shape order: every aisle with a pick is walked end to end, alternating direction, starting
	with the aisle nearest the start."""
	aisles: dict[float, list[int]] = {}
	for i, (x, _y) in enumerate(points):
		key = next((k for k in aisles if abs(k - x) <= tol), x)
		aisles.setdefault(key, []).append(i)
	keys = sorted(aisles)
	# begin at the end of the aisle row closest to the start
	if keys and abs(start[0] - keys[-1]) < abs(start[0] - keys[0]):
		keys.reverse()
	order = []
	for n, key in enumerate(keys):
		stops = sorted(aisles[key], key=lambda i: points[i][1], reverse=bool(n % 2))
		order.extend(stops)
	return order


def plan_route(
	stops: list[dict],
	start,
	end=None,
	*,
	method: str = "Nearest Neighbour",
	aisle_length: float = 30.0,
	back_cross_aisle: bool = True,
) -> dict:
	"""Order a wave's stops for walking.

	stops: [{"key": ..., "x": float, "y": float}] in the order they would otherwise be walked (order by order).
	Returns the keys in walking order, the walk in metres, the walk in the given order and the share saved.
	"""

	def dist(a, b):
		return walk_distance(a, b, aisle_length, back_cross_aisle)

	points = [(float(s["x"] or 0), float(s["y"] or 0)) for s in stops]
	naive = route_length(points, start, end, dist)
	if not points:
		return {"order": [], "distance": 0.0, "naive_distance": 0.0, "saved_percent": 0.0, "method": method}
	if method == "S-Shape":
		order = s_shape(points, start)
	else:
		order = two_opt(nearest_neighbour(points, start, dist), points, start, end, dist)
		method = "Nearest Neighbour + 2-opt"
	distance = route_length([points[i] for i in order], start, end, dist)
	if distance > naive:
		# a heuristic should never make things worse than the order we were given
		order, distance = list(range(len(points))), naive
	saved = (naive - distance) / naive * 100 if naive else 0.0
	return {
		"order": [stops[i]["key"] for i in order],
		"distance": round(distance, 1),
		"naive_distance": round(naive, 1),
		"saved_percent": round(saved, 1),
		"method": method,
	}


def pick_minutes(
	distance: float, picks: int, walk_speed: float = 1.0, seconds_per_pick: float = 20.0
) -> float:
	return round((distance / (walk_speed or 1.0) + picks * (seconds_per_pick or 0)) / 60.0, 1)


# ---------------------------------------------------------------- picking stock
def _day(value):
	if value is None or value == "":
		return None
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	return date.fromisoformat(str(value)[:10])


def allocate(qty: float, rows: list[dict], strategy: str = "FEFO", today=None) -> tuple[list[tuple], float]:
	"""Choose where to pick `qty` from.

	rows: [{"key", "available", "expiry_date", "first_in_on", "location_type", "pick_sequence"}]. Expired
	batches are never picked. Returns ([(key, qty)], short).
	"""
	today = _day(today) or date.today()
	usable = []
	for r in rows:
		if (r.get("available") or 0) <= EPS:
			continue
		expiry = _day(r.get("expiry_date"))
		if expiry and expiry < today:
			continue
		usable.append(r)

	def rank(r):
		return PICK_TYPE_RANK.get(r.get("location_type"), 3)

	def expiry_key(r):
		return _day(r.get("expiry_date")) or date.max

	def age_key(r):
		value = r.get("first_in_on")
		return str(value) if value else "9999"

	def seq(r):
		return r.get("pick_sequence") or 0

	if strategy == "FIFO":
		usable.sort(key=lambda r: (age_key(r), rank(r), seq(r)))
	elif strategy == "Fewest Locations":
		whole = [r for r in usable if r["available"] + EPS >= qty]
		if whole:
			best = min(whole, key=lambda r: (rank(r), expiry_key(r), seq(r)))
			return [(best["key"], qty)], 0.0
		usable.sort(key=lambda r: (-r["available"], expiry_key(r), rank(r)))
	else:
		usable.sort(key=lambda r: (expiry_key(r), rank(r), age_key(r), seq(r)))

	out, left = [], float(qty)
	for r in usable:
		if left <= EPS:
			break
		take = min(r["available"], left)
		out.append((r["key"], take))
		left -= take
	return out, max(round(left, 6), 0.0)


# ---------------------------------------------------------------- putaway
def location_class(loc: dict) -> str:
	return loc.get("storage_class") or loc.get("zone_storage_class") or "General"


def room_for(loc: dict, item: dict, max_fill_percent: float = 95.0, allow_types=STORAGE_TYPES) -> float:
	"""How many units of `item` still fit in a location (INF when nothing limits it)."""
	if loc.get("status", "Active") != "Active" or loc.get("location_type") not in allow_types:
		return 0.0
	if location_class(loc) != (item.get("storage_class") or "General"):
		return 0.0
	slot = (item.get("slots") or {}).get(loc["name"])
	if loc.get("location_type") == "Pick Face" and loc.get("slotted") and not slot:
		# a pick face that is another item's slot only ever holds that item
		return 0.0
	here = (loc.get("items") or {}).get(item["item_code"])
	if loc.get("max_items") and not here and (loc.get("item_count") or 0) >= loc["max_items"]:
		return 0.0
	batch_no = item.get("batch_no")
	if here and batch_no and not loc.get("allow_mixed_batches", 1):
		others = [b for b in here.get("batches", []) if b and b != batch_no]
		if others:
			return 0.0
	fill = (max_fill_percent or 100.0) / 100.0
	caps = [INF]
	if loc.get("max_volume") and item.get("unit_volume"):
		free = loc["max_volume"] * fill - (loc.get("used_volume") or 0)
		caps.append(max(math.floor(free / item["unit_volume"] + EPS), 0))
	if loc.get("max_weight") and item.get("unit_weight"):
		free = loc["max_weight"] * fill - (loc.get("used_weight") or 0)
		caps.append(max(math.floor(free / item["unit_weight"] + EPS), 0))
	if slot:
		caps.append(max(slot - ((here or {}).get("qty") or 0), 0))
	return float(min(caps))


def rule_matches(rule: dict, item: dict, qty: float, today=None) -> bool:
	if rule.get("item_code") and rule["item_code"] != item.get("item_code"):
		return False
	if rule.get("item_group") and rule["item_group"] not in (
		item.get("item_groups") or [item.get("item_group")]
	):
		return False
	if rule.get("storage_class") and rule["storage_class"] != (item.get("storage_class") or "General"):
		return False
	if rule.get("velocity_class") and rule["velocity_class"] != item.get("velocity_class"):
		return False
	if rule.get("min_qty") and qty < rule["min_qty"]:
		return False
	if rule.get("expiry_within_days"):
		expiry = _day(item.get("expiry_date"))
		today = _day(today) or date.today()
		if not expiry or (expiry - today).days > rule["expiry_within_days"]:
			return False
	return True


def _order_candidates(strategy: str, locs: list[dict], item: dict) -> list[tuple[dict, str]]:
	code = item["item_code"]
	near = sorted(
		locs, key=lambda loc: (loc.get("distance") or 0, loc.get("pick_sequence") or 0, loc["name"])
	)
	same = [loc for loc in near if code in (loc.get("items") or {})]
	empty = [loc for loc in near if not loc.get("item_count")]
	rest = [loc for loc in near if loc not in same and loc not in empty]
	slots = [loc for loc in near if loc["name"] in (item.get("slots") or {})]
	if strategy == "Fixed Pick Face":
		return (
			[(loc, "pick face for this item") for loc in slots]
			+ [(loc, "same item already here") for loc in same if loc not in slots]
			+ [(loc, "nearest empty location") for loc in empty if loc not in slots]
		)
	if strategy == "Nearest Empty":
		return [(loc, "nearest empty location") for loc in empty] + [
			(loc, "nearest location with room") for loc in same + rest
		]
	if strategy == "Zone Fill":
		dense = sorted(locs, key=lambda loc: (loc.get("pick_sequence") or 0, loc["name"]))
		same_z = [loc for loc in dense if code in (loc.get("items") or {})]
		return [(loc, "same item already here") for loc in same_z] + [
			(loc, "next location with room in the zone") for loc in dense if loc not in same_z
		]
	# Consolidate
	return (
		[(loc, "same item already here") for loc in same]
		+ [(loc, "nearest empty location") for loc in empty]
		+ [(loc, "nearest location with room") for loc in rest]
	)


def suggest_putaway(
	qty: float,
	item: dict,
	locations: list[dict],
	rules: list[dict] | None = None,
	defaults: dict | None = None,
	today=None,
) -> dict:
	"""Where to put `qty` units away.

	The first enabled rule (by priority) that matches the item decides the strategy and may narrow the zone and
	location type; with no matching rule the default strategy runs over every storage location. When the rule's
	locations are full the default strategy is tried across the warehouse. Returns
	{"allocations": [{"location", "qty", "reason"}], "rule", "strategy", "unplaced"}.
	"""
	defaults = defaults or {}
	default_strategy = defaults.get("strategy") or "Consolidate"
	default_fill = defaults.get("max_fill_percent") or 95.0
	rule = next((r for r in (rules or []) if r.get("enabled", 1) and rule_matches(r, item, qty, today)), None)
	attempts = []
	if rule:
		scoped = [
			loc
			for loc in locations
			if (not rule.get("target_zone") or loc.get("zone") == rule["target_zone"])
			and (
				not rule.get("target_location_type")
				or loc.get("location_type") == rule["target_location_type"]
			)
		]
		types = (rule["target_location_type"],) if rule.get("target_location_type") else STORAGE_TYPES
		attempts.append(
			(
				rule.get("strategy") or default_strategy,
				scoped,
				rule.get("max_fill_percent") or default_fill,
				types,
				bool(rule.get("allow_split", 1)),
				f"rule {rule.get('name')}: ",
			)
		)
	if not rule and item.get("preferred_zone"):
		zoned = [loc for loc in locations if loc.get("zone") == item["preferred_zone"]]
		attempts.append((default_strategy, zoned, default_fill, STORAGE_TYPES, True, "preferred zone: "))
	attempts.append((default_strategy, locations, default_fill, STORAGE_TYPES, True, ""))

	left = float(qty)
	allocations: list[dict] = []
	used = {}
	strategy_used = None
	for strategy, locs, fill, types, split, prefix in attempts:
		if left <= EPS:
			break
		for loc, why in _order_candidates(strategy, locs, item):
			if left <= EPS:
				break
			room = room_for(loc, item, fill, types) - used.get(loc["name"], 0)
			if room <= EPS:
				continue
			if not split and room + EPS < left:
				continue
			take = min(room, left)
			allocations.append({"location": loc["name"], "qty": take, "reason": prefix + why})
			used[loc["name"]] = used.get(loc["name"], 0) + take
			left -= take
			strategy_used = strategy_used or strategy
			if not split:
				break
	return {
		"allocations": allocations,
		"rule": rule.get("name") if rule else None,
		"strategy": strategy_used or (rule or {}).get("strategy") or default_strategy,
		"unplaced": max(round(left, 6), 0.0),
	}


# ---------------------------------------------------------------- packing
def suggest_cartons(lines: list[dict], cartons: list[dict], fill: float = 0.85) -> list[dict]:
	"""Cartons for an order: the smallest single carton that takes everything, otherwise fill the largest and
	finish with the smallest that takes the rest.

	lines: [{"key", "qty", "unit_volume" (m³), "unit_weight" (kg)}]; cartons: [{"name", "volume" (m³),
	"max_weight" (kg), "tare" (kg)}]. Lines without a size count as nothing. Returns
	[{"carton", "lines": [(key, qty)], "volume", "weight"}].
	"""
	usable = sorted((c for c in cartons if (c.get("volume") or 0) > 0), key=lambda c: c["volume"])
	if not usable:
		return []
	units = [dict(line, left=float(line.get("qty") or 0)) for line in lines if (line.get("qty") or 0) > 0]

	def totals(rows):
		vol = sum((r.get("unit_volume") or 0) * r["left"] for r in rows)
		weight = sum((r.get("unit_weight") or 0) * r["left"] for r in rows)
		return vol, weight

	def fits(carton, vol, weight):
		limit = carton.get("max_weight") or INF
		return carton["volume"] * fill + EPS >= vol and limit + EPS >= weight

	out = []
	while any(r["left"] > EPS for r in units):
		rows = [r for r in units if r["left"] > EPS]
		vol, weight = totals(rows)
		single = next((c for c in usable if fits(c, vol, weight)), None)
		if single:
			out.append(
				{
					"carton": single["name"],
					"lines": [(r["key"], r["left"]) for r in rows],
					"volume": round(vol, 6),
					"weight": round(weight, 3),
				}
			)
			break
		big = usable[-1]
		cap_vol, cap_weight = big["volume"] * fill, big.get("max_weight") or INF
		box, box_vol, box_weight = [], 0.0, 0.0
		for r in sorted(rows, key=lambda r: -(r.get("unit_volume") or 0)):
			uv, uw = r.get("unit_volume") or 0, r.get("unit_weight") or 0
			n = r["left"]
			if uv:
				n = min(n, math.floor((cap_vol - box_vol) / uv + EPS))
			if uw:
				n = min(n, math.floor((cap_weight - box_weight) / uw + EPS))
			if n <= 0:
				continue
			box.append((r["key"], n))
			box_vol += uv * n
			box_weight += uw * n
			r["left"] -= n
		if not box:
			# a single unit is bigger than the largest carton: ship it on its own
			r = rows[0]
			box = [(r["key"], 1.0)]
			box_vol, box_weight = r.get("unit_volume") or 0, r.get("unit_weight") or 0
			r["left"] -= 1
		out.append(
			{"carton": big["name"], "lines": box, "volume": round(box_vol, 6), "weight": round(box_weight, 3)}
		)
	return out


def expected_weight(lines: list[tuple[float, float]], tare: float = 0.0) -> float:
	"""lines: [(qty, unit_weight)] -> contents plus the empty carton, in kg."""
	return round(sum((q or 0) * (w or 0) for q, w in lines) + (tare or 0), 3)


def weight_ok(expected: float, actual: float, tolerance_percent: float = 10.0) -> bool:
	if not expected or actual is None:
		return True
	return abs(actual - expected) <= expected * (tolerance_percent or 0) / 100.0 + EPS


# ---------------------------------------------------------------- velocity and counting
def abc_classes(picks: dict, a_percent: float = 80.0, b_percent: float = 95.0) -> dict:
	"""Pareto classes by number of picks: the items making up the first a_percent of all picks are A, up to
	b_percent B, the rest (and items never picked) C."""
	total = sum(v for v in picks.values() if v > 0)
	out, running = {}, 0.0
	for code, count in sorted(picks.items(), key=lambda kv: (-kv[1], kv[0])):
		if count <= 0 or not total:
			out[code] = "C"
			continue
		share_before = running / total * 100
		running += count
		out[code] = "A" if share_before < a_percent else "B" if share_before < b_percent else "C"
	return out


def due_locations(rows: list[dict], today, frequency: dict, limit: int | None = None) -> list[dict]:
	"""Locations due for a count. rows: [{"name", "velocity_class", "last_counted_on"}]; frequency days by class.
	Never-counted locations come first, then the most overdue, class A before B before C."""
	today = _day(today) or date.today()
	due = []
	for r in rows:
		cls = r.get("velocity_class") or "C"
		every = frequency.get(cls) or frequency.get("C") or 180
		last = _day(r.get("last_counted_on"))
		overdue = INF if not last else (today - last).days - every
		if overdue >= 0:
			due.append((overdue, cls, r["name"], r))
	due.sort(key=lambda t: (-t[0], t[1], t[2]))
	picked = [t[3] for t in due]
	return picked[:limit] if limit else picked


def count_variance(
	system_qty: float,
	counted_qty: float,
	valuation_rate: float = 0.0,
	tolerance_percent: float = 0.0,
	tolerance_value: float = 0.0,
) -> dict:
	"""A count line's variance and whether it is acceptable without a recount."""
	variance = round((counted_qty or 0) - (system_qty or 0), 6)
	value = round(variance * (valuation_rate or 0), 2)
	within = abs(variance) <= EPS
	if not within:
		by_percent = (
			bool(system_qty) and abs(variance) / abs(system_qty) * 100 <= (tolerance_percent or 0) + EPS
		)
		by_value = bool(tolerance_value) and abs(value) <= tolerance_value + EPS and bool(valuation_rate)
		within = by_percent or by_value
	return {"variance": variance, "value": value, "within_tolerance": within}


def accuracy(lines: list[dict]) -> float:
	"""Inventory record accuracy: share of counted lines within tolerance, in percent."""
	counted = [line for line in lines if line.get("counted")]
	if not counted:
		return 0.0
	good = sum(1 for line in counted if line.get("within_tolerance"))
	return round(good / len(counted) * 100, 1)


# ---------------------------------------------------------------- replenishment, docks, tasks
def replenish_qty(
	on_hand: float, pending: float, min_qty: float, max_qty: float, case_qty: float = 0.0
) -> float:
	"""How much to bring to a pick face: up to its maximum once it is at or below its minimum, in whole cases
	when the item has a case size."""
	current = (on_hand or 0) + (pending or 0)
	if not max_qty or current > (min_qty or 0) + EPS:
		return 0.0
	need = max_qty - current
	if case_qty and case_qty > 0:
		need = math.floor(need / case_qty + EPS) * case_qty
	return max(round(need, 6), 0.0)


def overlaps(start_a, end_a, start_b, end_b) -> bool:
	return start_a < end_b and start_b < end_a


def minutes_between(start, end) -> int:
	if not start or not end:
		return 0
	return round((end - start).total_seconds() / 60.0)


PRIORITY_WEIGHT = {"Urgent": 0, "High": 1, "Normal": 2, "Low": 3}


def rank_tasks(
	tasks: list[dict], here=None, now=None, dist=None, metres_per_hour: float = 60.0
) -> list[dict]:
	"""Order open tasks for an operator (task interleaving): priority first, then a mix of how far away the
	task starts and how long it has waited. An hour of waiting is worth `metres_per_hour` metres of walking."""
	dist = dist or walk_distance

	def score(t):
		walk = dist(here, t["xy"]) if here and t.get("xy") else 0.0
		age_hours = (now - t["created"]).total_seconds() / 3600.0 if now and t.get("created") else 0.0
		return (
			PRIORITY_WEIGHT.get(t.get("priority"), 2),
			walk - age_hours * metres_per_hour,
			t.get("name", ""),
		)

	return sorted(tasks, key=score)


def occupancy(fill_percent: float, qty: float) -> str:
	if not qty or qty <= EPS:
		return "Empty"
	return "Full" if (fill_percent or 0) >= 95 - EPS else "Partial"
