frappe.listview_settings["WMS Move Task"] = {
	add_fields: ["status", "task_type"],
	get_indicator(doc) {
		return ware_flow.indicator(doc.status);
	},
};
