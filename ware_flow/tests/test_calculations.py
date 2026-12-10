"""Unit tests for the pure warehouse arithmetic and the barcode helpers (no database needed)."""

from datetime import date, datetime, timedelta
from typing import ClassVar

try:
	from frappe.tests import UnitTestCase
except ImportError:  # Frappe 14 and 15
	from frappe.tests.utils import FrappeTestCase as UnitTestCase

from ware_flow.utils.barcodes import (
	CODE128,
	code128_modules,
	code128_svg,
	code128_values,
	gs1_date,
	gs1_parse,
	gtin_check_digit,
	gtin_forms,
	gtin_valid,
)
from ware_flow.utils.calculations import (
	abc_classes,
	accuracy,
	aisle_index,
	allocate,
	build_location_code,
	count_variance,
	due_locations,
	expected_weight,
	location_class,
	location_xy,
	minutes_between,
	nearest_neighbour,
	occupancy,
	overlaps,
	pick_minutes,
	plan_route,
	rank_tasks,
	replenish_qty,
	room_for,
	route_length,
	rule_matches,
	s_shape,
	suggest_cartons,
	suggest_putaway,
	two_opt,
	walk_distance,
	walk_sequence,
	weight_ok,
)

TODAY = date(2026, 11, 29)


def loc(name, **values):
	base = {
		"name": name,
		"zone": "DC1-A",
		"location_type": "Storage",
		"status": "Active",
		"max_volume": 1.0,
		"max_weight": 500,
		"used_volume": 0,
		"used_weight": 0,
		"max_items": 0,
		"item_count": 0,
		"allow_mixed_batches": 1,
		"items": {},
		"distance": 10,
		"pick_sequence": 1,
	}
	base.update(values)
	return base


ITEM = {
	"item_code": "BOX",
	"item_group": "Boxes",
	"storage_class": "General",
	"unit_volume": 0.01,
	"unit_weight": 1.0,
}


class TestLayout(UnitTestCase):
	def test_aisle_index(self):
		self.assertEqual(
			[aisle_index(a) for a in ("A", "b", "Z", "AA", "1", "03", "", None)], [0, 1, 25, 26, 0, 2, 0, 0]
		)

	def test_location_codes_and_positions(self):
		self.assertEqual(build_location_code("dc1", "a", 1, 2), "DC1-A-01-2")
		self.assertEqual(build_location_code("DC1", "B", 12, 1, 3), "DC1-B-12-1-3")
		self.assertEqual(build_location_code("DC1", "DOCK"), "DC1-DOCK")
		self.assertEqual(location_xy("C", 3, aisle_pitch=3, bay_width=1.2), (6.0, 3.0))

	def test_walk_distance(self):
		# same aisle: straight along it
		self.assertEqual(walk_distance((0, 2), (0, 10)), 8)
		# two aisles: via the front (2 + 4) beats via the back (28 + 26)
		self.assertEqual(walk_distance((0, 2), (3, 4), aisle_length=30), 3 + 6)
		# deep in both aisles: via the back cross aisle
		self.assertEqual(walk_distance((0, 28), (3, 27), aisle_length=30), 3 + 2 + 3)
		# no back cross aisle: always the front
		self.assertEqual(walk_distance((0, 28), (3, 27), aisle_length=30, back_cross_aisle=False), 3 + 55)
		# from a dock standing in front of the aisles
		self.assertEqual(walk_distance((0, -3), (6, 5)), 6 + 8)

	def test_route_beats_order_sequence(self):
		stops = [
			{"key": "A-28", "x": 0, "y": 28},
			{"key": "C-2", "x": 6, "y": 2},
			{"key": "A-2", "x": 0, "y": 2},
			{"key": "C-28", "x": 6, "y": 28},
			{"key": "B-15", "x": 3, "y": 15},
		]
		plan = plan_route(stops, start=(0, -3), end=(0, -3), aisle_length=30)
		self.assertEqual(sorted(plan["order"]), sorted(s["key"] for s in stops))
		self.assertLess(plan["distance"], plan["naive_distance"])
		self.assertGreater(plan["saved_percent"], 0)
		points = {s["key"]: (s["x"], s["y"]) for s in stops}
		self.assertAlmostEqual(
			route_length([points[k] for k in plan["order"]], (0, -3), (0, -3)), plan["distance"], 1
		)

	def test_route_never_worse_than_given(self):
		stops = [{"key": "a", "x": 0, "y": 1}, {"key": "b", "x": 0, "y": 2}]
		plan = plan_route(stops, start=(0, 0))
		self.assertEqual(plan["order"], ["a", "b"])
		self.assertEqual(plan["saved_percent"], 0)
		self.assertEqual(plan_route([], (0, 0))["distance"], 0)

	def test_s_shape_alternates(self):
		points = [(3, 5), (0, 20), (0, 4), (3, 25)]
		order = s_shape(points, start=(0, -3))
		# aisle at x=0 upwards, then x=3 downwards
		self.assertEqual(order, [2, 1, 3, 0])

	def test_pick_minutes(self):
		self.assertEqual(pick_minutes(120, 6, walk_speed=1, seconds_per_pick=20), 4.0)


class TestAllocation(UnitTestCase):
	ROWS: ClassVar[list[dict]] = [
		{
			"key": "bulk-late",
			"available": 50,
			"expiry_date": date(2027, 6, 1),
			"location_type": "Bulk",
			"first_in_on": "2026-10-01",
		},
		{
			"key": "face-soon",
			"available": 8,
			"expiry_date": date(2026, 12, 15),
			"location_type": "Pick Face",
			"first_in_on": "2026-11-20",
		},
		{
			"key": "store-soon",
			"available": 30,
			"expiry_date": date(2026, 12, 15),
			"location_type": "Storage",
			"first_in_on": "2026-09-01",
		},
		{"key": "expired", "available": 99, "expiry_date": date(2026, 11, 1), "location_type": "Pick Face"},
		{"key": "empty", "available": 0, "location_type": "Pick Face"},
	]

	def test_fefo_takes_earliest_expiry_and_pick_faces_first(self):
		picks, short = allocate(20, self.ROWS, "FEFO", TODAY)
		self.assertEqual(picks, [("face-soon", 8), ("store-soon", 12)])
		self.assertEqual(short, 0)

	def test_fifo_takes_oldest_stock(self):
		picks, _short = allocate(40, self.ROWS, "FIFO", TODAY)
		self.assertEqual(picks[0], ("store-soon", 30))

	def test_fewest_locations(self):
		picks, _short = allocate(40, self.ROWS, "Fewest Locations", TODAY)
		self.assertEqual(picks, [("bulk-late", 40)])

	def test_expired_and_short(self):
		picks, short = allocate(100, self.ROWS, "FEFO", TODAY)
		self.assertNotIn("expired", [k for k, _q in picks])
		self.assertEqual(short, 12)


class TestPutaway(UnitTestCase):
	def test_room_by_volume_weight_and_slot(self):
		self.assertEqual(room_for(loc("L1", max_volume=1.0), ITEM, 100), 100)
		self.assertEqual(room_for(loc("L1", max_volume=1.0, used_volume=0.5), ITEM, 90), 40)
		self.assertEqual(room_for(loc("L1", max_volume=0, max_weight=30), ITEM, 100), 30)
		slot_item = dict(ITEM, slots={"F1": 25})
		face = loc("F1", location_type="Pick Face", items={"BOX": {"qty": 5, "batches": []}}, item_count=1)
		self.assertEqual(room_for(face, slot_item, 100), 20)

	def test_room_respects_class_mixing_and_status(self):
		self.assertEqual(room_for(loc("L1", status="Blocked"), ITEM), 0)
		self.assertEqual(room_for(loc("L1", zone_storage_class="Frozen"), ITEM), 0)
		self.assertEqual(room_for(loc("L1", max_items=1, item_count=1, items={"OTHER": {"qty": 1}}), ITEM), 0)
		mixed = loc("L1", allow_mixed_batches=0, items={"BOX": {"qty": 2, "batches": ["B1"]}}, item_count=1)
		self.assertEqual(room_for(mixed, dict(ITEM, batch_no="B2")), 0)
		self.assertGreater(room_for(mixed, dict(ITEM, batch_no="B1")), 0)
		self.assertEqual(room_for(loc("D1", location_type="Receiving"), ITEM), 0)

	def test_slotted_pick_face_only_takes_its_own_item(self):
		face = loc("F1", location_type="Pick Face", slotted=True)
		self.assertEqual(room_for(face, ITEM), 0)
		self.assertGreater(room_for(face, dict(ITEM, slots={"F1": 25})), 0)
		# a pick face nobody is slotted to takes anything
		self.assertGreater(room_for(loc("F2", location_type="Pick Face"), ITEM), 0)

	def test_consolidate_goes_next_to_the_same_item(self):
		locations = [
			loc("EMPTY", distance=2),
			loc("SAME", distance=9, items={"BOX": {"qty": 10, "batches": []}}, item_count=1),
		]
		result = suggest_putaway(20, ITEM, locations, defaults={"strategy": "Consolidate"})
		self.assertEqual(result["allocations"][0]["location"], "SAME")
		self.assertIn("same item", result["allocations"][0]["reason"])

	def test_split_when_one_location_is_not_enough(self):
		locations = [loc("L1", max_volume=0.1, distance=1), loc("L2", max_volume=0.1, distance=2)]
		result = suggest_putaway(
			15, ITEM, locations, defaults={"strategy": "Nearest Empty", "max_fill_percent": 100}
		)
		self.assertEqual([(a["location"], a["qty"]) for a in result["allocations"]], [("L1", 10), ("L2", 5)])
		self.assertEqual(result["unplaced"], 0)

	def test_rule_sends_cold_items_to_the_cold_zone(self):
		cold = dict(ITEM, storage_class="Chilled")
		rules = [
			{
				"name": "Cold chain",
				"storage_class": "Chilled",
				"strategy": "Zone Fill",
				"target_zone": "DC1-COLD",
			}
		]
		locations = [
			loc("WARM", zone="DC1-A", distance=1),
			loc("COLD-2", zone="DC1-COLD", zone_storage_class="Chilled", pick_sequence=2),
			loc("COLD-1", zone="DC1-COLD", zone_storage_class="Chilled", pick_sequence=1),
		]
		result = suggest_putaway(5, cold, locations, rules)
		self.assertEqual(result["rule"], "Cold chain")
		self.assertEqual(result["allocations"][0]["location"], "COLD-1")

	def test_full_rule_zone_falls_back_to_the_warehouse(self):
		rules = [{"name": "Zone B", "strategy": "Zone Fill", "target_zone": "DC1-B"}]
		locations = [loc("B1", zone="DC1-B", status="Blocked"), loc("A1", zone="DC1-A")]
		result = suggest_putaway(5, ITEM, locations, rules)
		self.assertEqual(result["allocations"][0]["location"], "A1")

	def test_nothing_fits(self):
		result = suggest_putaway(5, ITEM, [loc("L1", max_volume=0.01, used_volume=0.01)])
		self.assertEqual(result["allocations"], [])
		self.assertEqual(result["unplaced"], 5)

	def test_rule_conditions(self):
		rule = {"item_group": "Boxes", "min_qty": 10, "expiry_within_days": 30}
		near = dict(ITEM, expiry_date=TODAY + timedelta(days=10))
		self.assertTrue(rule_matches(rule, near, 12, TODAY))
		self.assertFalse(rule_matches(rule, near, 5, TODAY))
		self.assertFalse(rule_matches(rule, dict(ITEM, expiry_date=TODAY + timedelta(days=90)), 12, TODAY))
		self.assertTrue(rule_matches({"item_group": "All"}, dict(ITEM, item_groups=["Boxes", "All"]), 1))


class TestPacking(UnitTestCase):
	CARTONS: ClassVar[list[dict]] = [
		{"name": "S", "volume": 0.01, "max_weight": 5},
		{"name": "L", "volume": 0.05, "max_weight": 20},
	]

	def test_single_smallest_carton(self):
		out = suggest_cartons(
			[{"key": "a", "qty": 4, "unit_volume": 0.001, "unit_weight": 0.5}], self.CARTONS
		)
		self.assertEqual([c["carton"] for c in out], ["S"])

	def test_several_cartons_when_too_big(self):
		lines = [{"key": "a", "qty": 60, "unit_volume": 0.001, "unit_weight": 0.5}]
		out = suggest_cartons(lines, self.CARTONS, fill=1.0)
		self.assertEqual(sum(q for c in out for _k, q in c["lines"]), 60)
		self.assertEqual(out[0]["carton"], "L")
		self.assertTrue(all(c["weight"] <= 20 for c in out))

	def test_weights(self):
		self.assertEqual(expected_weight([(2, 1.5), (1, 0.25)], tare=0.4), 3.65)
		self.assertTrue(weight_ok(10, 10.8, 10))
		self.assertFalse(weight_ok(10, 12, 10))
		self.assertTrue(weight_ok(0, 3, 10))


class TestCounting(UnitTestCase):
	def test_abc(self):
		classes = abc_classes({"a": 70, "b": 15, "c": 10, "d": 5, "never": 0})
		self.assertEqual(classes, {"a": "A", "b": "A", "c": "B", "d": "C", "never": "C"})

	def test_due_locations(self):
		rows = [
			{"name": "new", "velocity_class": "C", "last_counted_on": None},
			{"name": "a-late", "velocity_class": "A", "last_counted_on": TODAY - timedelta(days=45)},
			{"name": "c-fresh", "velocity_class": "C", "last_counted_on": TODAY - timedelta(days=20)},
			{"name": "b-due", "velocity_class": "B", "last_counted_on": TODAY - timedelta(days=90)},
		]
		due = due_locations(rows, TODAY, {"A": 30, "B": 90, "C": 180})
		self.assertEqual([r["name"] for r in due], ["new", "a-late", "b-due"])
		self.assertEqual(len(due_locations(rows, TODAY, {"A": 30, "B": 90, "C": 180}, limit=1)), 1)

	def test_variance_and_tolerance(self):
		self.assertTrue(count_variance(100, 99, 2, tolerance_percent=2)["within_tolerance"])
		self.assertFalse(count_variance(100, 90, 2, tolerance_percent=2)["within_tolerance"])
		result = count_variance(10, 7, 5.0, tolerance_value=20)
		self.assertEqual((result["variance"], result["value"], result["within_tolerance"]), (-3, -15, True))
		self.assertFalse(count_variance(0, 1, 0, tolerance_percent=50)["within_tolerance"])

	def test_accuracy(self):
		lines = [{"counted": 1, "within_tolerance": 1}] * 3 + [
			{"counted": 1, "within_tolerance": 0},
			{"counted": 0},
		]
		self.assertEqual(accuracy(lines), 75.0)
		self.assertEqual(accuracy([]), 0)


class TestReplenishmentAndTasks(UnitTestCase):
	def test_replenish_in_cases(self):
		self.assertEqual(replenish_qty(4, 0, 5, 40, case_qty=12), 36)
		self.assertEqual(replenish_qty(4, 0, 5, 40), 36)
		self.assertEqual(replenish_qty(6, 0, 5, 40, 12), 0)
		self.assertEqual(replenish_qty(2, 10, 5, 40, 12), 0)
		self.assertEqual(replenish_qty(0, 0, 5, 10, 12), 0)

	def test_dock_overlaps_and_minutes(self):
		start = datetime(2026, 11, 29, 9, 0)
		self.assertTrue(
			overlaps(
				start, start + timedelta(hours=1), start + timedelta(minutes=30), start + timedelta(hours=2)
			)
		)
		self.assertFalse(
			overlaps(
				start, start + timedelta(hours=1), start + timedelta(hours=1), start + timedelta(hours=2)
			)
		)
		self.assertEqual(minutes_between(start, start + timedelta(minutes=95)), 95)
		self.assertEqual(minutes_between(None, start), 0)

	def test_rank_tasks(self):
		now = datetime(2026, 11, 29, 12, 0)
		tasks = [
			{"name": "far-old", "priority": "Normal", "xy": (30, 20), "created": now - timedelta(hours=3)},
			{"name": "near-new", "priority": "Normal", "xy": (0, 2), "created": now},
			{"name": "urgent", "priority": "Urgent", "xy": (60, 20), "created": now},
		]
		ranked = [t["name"] for t in rank_tasks(tasks, here=(0, 0), now=now)]
		self.assertEqual(ranked[0], "urgent")
		self.assertEqual(ranked[1], "far-old")

	def test_occupancy(self):
		self.assertEqual([occupancy(0, 0), occupancy(40, 3), occupancy(96, 3)], ["Empty", "Partial", "Full"])


class TestBarcodes(UnitTestCase):
	def test_code128_table(self):
		self.assertEqual(len(CODE128), 107)
		for pattern in CODE128[:106]:
			self.assertEqual(sum(map(int, pattern)), 11)
			self.assertEqual(sum(int(pattern[k]) for k in (0, 2, 4)) % 2, 0)

	def test_code128_values_and_check(self):
		# start B, P J J 1 2 3 C, check (104 + 1*48 + 2*42 + 3*42 + 4*17 + 5*18 + 6*19 + 7*35) % 103
		self.assertEqual(code128_values("PJJ123C", "B"), [104, 48, 42, 42, 17, 18, 19, 35, 55, 106])
		# code set C for an even run of digits
		self.assertEqual(code128_values("123456")[:4], [105, 12, 34, 56])
		# mixed text keeps B and switches to C for a long digit run at the end
		values = code128_values("DC1-2026001234")
		self.assertIn(99, values)
		modules = code128_modules("DC1-A-01-2")
		self.assertTrue(modules.startswith("11010010000"))  # start B = 211214
		self.assertTrue(modules.endswith("1100011101011"))  # stop = 2331112
		with self.assertRaises(ValueError):
			code128_values("é")

	def test_code128_svg(self):
		svg = code128_svg("HU-000123")
		self.assertTrue(svg.startswith("<svg"))
		self.assertIn("HU-000123", svg)

	def test_gtin(self):
		self.assertEqual(gtin_check_digit("400638133393"), 1)
		self.assertTrue(gtin_valid("4006381333931"))
		self.assertFalse(gtin_valid("4006381333932"))
		self.assertEqual(gtin_forms("04006381333931"), ["04006381333931", "4006381333931"])

	def test_gs1_dates(self):
		self.assertEqual(gs1_date("261231", TODAY), date(2026, 12, 31))
		self.assertEqual(gs1_date("270200", TODAY), date(2027, 2, 28))
		self.assertEqual(gs1_date("991231", TODAY), date(1999, 12, 31))
		self.assertIsNone(gs1_date("261301", TODAY))

	def test_gs1_parse(self):
		human = gs1_parse("(01)04006381333931(17)270630(10)LOT-7(37)12", TODAY)
		self.assertEqual(
			(human["gtin"], human["expiry"], human["batch"], human["qty"]),
			("04006381333931", date(2027, 6, 30), "LOT-7", 12),
		)
		self.assertTrue(human["gtin_valid"])
		raw = gs1_parse("]C10104006381333931" + "10LOT-7\x1d" + "17270630" + "3102001250", TODAY)
		self.assertEqual(
			(raw["batch"], raw["expiry"], raw["net_weight_kg"]), ("LOT-7", date(2027, 6, 30), 12.5)
		)
		self.assertEqual(gs1_parse("00376104250021234569", TODAY)["sscc"], "376104250021234569")
		self.assertIsNone(gs1_parse("DC1-A-01-2", TODAY))
		self.assertIsNone(gs1_parse("", TODAY))


class TestRouting(UnitTestCase):
	def test_aisle_index(self):
		self.assertEqual(
			[aisle_index(a) for a in ("A", "b", "Z", "AA", "1", "03", "", None)], [0, 1, 25, 26, 0, 2, 0, 0]
		)

	def test_walk_sequence_orders_aisle_then_bay_then_level(self):
		order = sorted([("B", 1, 1), ("A", 2, 1), ("A", 1, 2), ("A", 1, 1)], key=lambda r: walk_sequence(*r))
		self.assertEqual(order, [("A", 1, 1), ("A", 1, 2), ("A", 2, 1), ("B", 1, 1)])

	def test_walk_distance(self):
		self.assertEqual(walk_distance((0, 5), (0, 20)), 15)  # same aisle
		self.assertEqual(walk_distance((0, 5), (4, 10)), 4 + 15)  # out the front and back in
		self.assertEqual(walk_distance((0, 25), (4, 28)), 4 + 7)  # the back cross aisle is shorter
		self.assertEqual(walk_distance((0, 25), (4, 28), back_cross_aisle=False), 4 + 53)

	def test_nearest_neighbour_and_two_opt(self):
		def line(a, b):
			return abs(a - b)

		points = [3, 1, 2]
		self.assertEqual(nearest_neighbour(points, 0, line), [1, 2, 0])
		self.assertEqual(two_opt([0, 1, 2], points, 0, dist=line), [1, 2, 0])
		self.assertEqual(two_opt([0], points, 0, dist=line), [0])

	def test_location_class(self):
		self.assertEqual(location_class({"storage_class": "Cold"}), "Cold")
		self.assertEqual(location_class({"zone_storage_class": "Bulk"}), "Bulk")
		self.assertEqual(location_class({}), "General")
