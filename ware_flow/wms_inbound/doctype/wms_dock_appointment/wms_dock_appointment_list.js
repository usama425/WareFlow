frappe.listview_settings["WMS Dock Appointment"] = {
	add_fields: ["status", "direction"],
	get_indicator(doc) {
		return ware_flow.indicator(doc.status);
	},
};
