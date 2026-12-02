// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Operator", {
	setup(frm) {
		frm.set_query("user", () => ({ filters: { enabled: 1, user_type: "System User" } }));
		// a Table MultiSelect takes its query on the table field
		frm.set_query("warehouses", () => ({ filters: { wms_enabled: 1 } }));
	},

	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Scan Log"), () => frappe.set_route("List", "WMS Scan Log", { user: frm.doc.name }));
	},
});
