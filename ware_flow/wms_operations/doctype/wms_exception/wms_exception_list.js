frappe.listview_settings["WMS Exception"] = {
	add_fields: ["status", "exception_type"],
	get_indicator(doc) {
		return ware_flow.indicator(doc.status);
	},
};
