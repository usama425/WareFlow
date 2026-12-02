frappe.listview_settings["WMS Cycle Count"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		return ware_flow.indicator(doc.status);
	},
};
