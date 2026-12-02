frappe.listview_settings["WMS Pick Wave"] = {
	add_fields: ["status", "progress"],
	get_indicator(doc) {
		return ware_flow.indicator(doc.status);
	},
};
