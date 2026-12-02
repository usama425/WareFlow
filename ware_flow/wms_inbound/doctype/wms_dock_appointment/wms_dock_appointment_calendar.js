// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.views.calendar["WMS Dock Appointment"] = {
	field_map: {
		start: "scheduled_start",
		end: "scheduled_end",
		id: "name",
		title: "title",
		color: "color",
	},
	filters: [
		{ fieldtype: "Link", fieldname: "warehouse", options: "Warehouse", label: __("Warehouse") },
		{ fieldtype: "Link", fieldname: "dock_door", options: "WMS Location", label: __("Dock Door") },
		{
			fieldtype: "Select",
			fieldname: "direction",
			options: "\nInbound\nOutbound",
			label: __("Direction"),
		},
	],
	get_events_method: "frappe.desk.calendar.get_events",
};
