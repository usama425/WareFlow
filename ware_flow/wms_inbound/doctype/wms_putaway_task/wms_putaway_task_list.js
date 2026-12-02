frappe.listview_settings["WMS Putaway Task"] = {
	add_fields: ["status", "priority"],
	get_indicator(doc) {
		return ware_flow.indicator(doc.status);
	},
};
