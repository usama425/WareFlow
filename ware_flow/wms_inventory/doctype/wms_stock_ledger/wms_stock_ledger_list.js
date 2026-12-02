frappe.listview_settings["WMS Stock Ledger"] = {
	add_fields: ["qty_change", "movement"],
	get_indicator(doc) {
		return [__(doc.movement), flt(doc.qty_change) < 0 ? "red" : "green", `movement,=,${doc.movement}`];
	},
};
