"""Creating a warehouse's locations in bulk: every aisle, bay and level of a block of racking."""

import frappe
from frappe import _
from frappe.utils import cint, flt

from ware_flow.utils.calculations import aisle_index, build_location_code, location_xy, walk_sequence
from ware_flow.utils.settings import wms_warehouse


def aisle_names(spec: str) -> list[str]:
	""" "A-D" -> A, B, C, D; "A,C,F" -> A, C, F; "1-3" -> 01, 02, 03."""
	out = []
	for part in (spec or "").replace(" ", "").split(","):
		if not part:
			continue
		if "-" in part:
			start, end = part.split("-", 1)
			if start.isdigit() and end.isdigit():
				out += [f"{n:02d}" for n in range(int(start), int(end) + 1)]
			else:
				out += [chr(c) for c in range(ord(start.upper()[0]), ord(end.upper()[0]) + 1)]
		else:
			out.append(part.upper())
	return list(dict.fromkeys(out))


def generate(
	warehouse: str,
	aisles: str,
	bay_from: int = 1,
	bay_to: int = 10,
	level_from: int = 1,
	level_to: int = 1,
	zone: str | None = None,
	location_type: str = "Storage",
	pick_face_levels: str = "",
	max_volume: float = 0,
	max_weight: float = 0,
	max_items: int = 0,
) -> dict:
	"""Create every missing location of a block of racking. Levels listed in pick_face_levels (e.g. "1") become
	pick faces. Returns how many were created and skipped."""
	wh = wms_warehouse(warehouse, active_only=False)
	if not wh:
		frappe.throw(_("Create the WMS Warehouse for {0} first.").format(warehouse))
	names = aisle_names(aisles)
	if not names:
		frappe.throw(_("Give the aisles, e.g. A-D."))
	faces = {cint(x) for x in (pick_face_levels or "").replace(" ", "").split(",") if x}
	total = len(names) * (cint(bay_to) - cint(bay_from) + 1) * (cint(level_to) - cint(level_from) + 1)
	if total > 5000:
		frappe.throw(_("That is {0} locations; create at most 5000 at a time.").format(total))
	created = skipped = 0
	for aisle in names:
		for bay in range(cint(bay_from), cint(bay_to) + 1):
			x, y = location_xy(aisle, bay, flt(wh.aisle_pitch) or 3, flt(wh.bay_width) or 1.2)
			for level in range(cint(level_from), cint(level_to) + 1):
				code = build_location_code(wh.code, aisle, bay, level)
				if frappe.db.exists("WMS Location", code):
					skipped += 1
					continue
				doc = frappe.get_doc(
					{
						"doctype": "WMS Location",
						"location_code": code,
						"warehouse": warehouse,
						"zone": zone,
						"location_type": "Pick Face" if level in faces else location_type,
						"aisle": aisle,
						"bay": bay,
						"level": level,
						"x": x,
						"y": y,
						"pick_sequence": walk_sequence(aisle, bay, level),
						"max_volume": flt(max_volume),
						"max_weight": flt(max_weight),
						"max_items": cint(max_items),
					}
				)
				doc.flags.ignore_permissions = True
				doc.insert()
				created += 1
	return {
		"created": created,
		"skipped": skipped,
		"aisles": len(names),
		"first_aisle_index": aisle_index(names[0]),
	}
