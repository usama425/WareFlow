# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from ware_flow.utils.reports import conditions


def execute(filters=None):
	"""Batches in the locations that have expired or expire within the chosen number of days."""
	filters = frappe._dict(filters or {})
	days = cint(filters.days) if filters.days not in (None, "") else 60
	today = getdate(nowdate())
	where, values = conditions(
		filters, {"warehouse": "s.warehouse", "zone": "s.zone", "item_code": "s.item_code"}, "s.warehouse"
	)
	values["until"] = add_days(today, days)
	rows = frappe.db.sql(
		f"""select s.item_code, s.item_name, s.batch_no, s.expiry_date, s.location, l.location_type, s.zone,
			s.qty, s.reserved_qty, coalesce(bin.valuation_rate, 0) as valuation_rate, s.warehouse
		from `tabWMS Location Stock` s
		join `tabWMS Location` l on l.name = s.location
		left join `tabBin` bin on bin.item_code = s.item_code and bin.warehouse = s.warehouse
		where s.qty > 0 and s.expiry_date is not null and s.expiry_date <= %(until)s{where}
		order by s.expiry_date asc, s.item_code, s.location""",
		values,
		as_dict=True,
	)
	for r in rows:
		r.days_left = (getdate(r.expiry_date) - today).days
		r.value = flt(r.qty) * flt(r.valuation_rate)
		r.status = (
			_("Expired") if r.days_left < 0 else _("Expires today") if r.days_left == 0 else _("Expiring")
		)
		r.advice = (
			_("Move to quarantine")
			if r.days_left < 0 and r.location_type != "Quarantine"
			else _("Pick first")
			if r.location_type == "Pick Face"
			else _("Bring to a pick face")
			if r.days_left <= 14
			else ""
		)
	expired = [r for r in rows if r.days_left < 0]
	summary = [
		{
			"label": _("Expired"),
			"value": sum(flt(r.value) for r in expired),
			"datatype": "Currency",
			"indicator": "red",
		},
		{
			"label": _("Expiring within {0} days").format(days),
			"value": sum(flt(r.value) for r in rows if r.days_left >= 0),
			"datatype": "Currency",
			"indicator": "orange",
		},
		{
			"label": _("Batches"),
			"value": len({(r.item_code, r.batch_no) for r in rows}),
			"datatype": "Int",
			"indicator": "blue",
		},
	]
	return columns(), rows, None, None, summary


def columns():
	return [
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 170},
		{"fieldname": "batch_no", "label": _("Batch"), "fieldtype": "Link", "options": "Batch", "width": 130},
		{"fieldname": "expiry_date", "label": _("Expiry"), "fieldtype": "Date", "width": 95},
		{"fieldname": "days_left", "label": _("Days Left"), "fieldtype": "Int", "width": 80},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{
			"fieldname": "location",
			"label": _("Location"),
			"fieldtype": "Link",
			"options": "WMS Location",
			"width": 140,
		},
		{"fieldname": "location_type", "label": _("Type"), "fieldtype": "Data", "width": 90},
		{"fieldname": "qty", "label": _("Qty"), "fieldtype": "Float", "width": 80},
		{"fieldname": "reserved_qty", "label": _("Reserved"), "fieldtype": "Float", "width": 85},
		{"fieldname": "value", "label": _("Value"), "fieldtype": "Currency", "width": 110},
		{"fieldname": "advice", "label": _("Advice"), "fieldtype": "Data", "width": 160},
		{
			"fieldname": "warehouse",
			"label": _("Warehouse"),
			"fieldtype": "Link",
			"options": "Warehouse",
			"width": 150,
		},
	]
