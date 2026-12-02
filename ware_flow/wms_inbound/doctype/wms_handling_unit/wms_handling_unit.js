// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Handling Unit", {
	setup(frm) {
		frm.set_query("current_location", () => ({ filters: { warehouse: frm.doc.warehouse } }));
	},

	refresh(frm) {
		if (!frm.is_new()) frm.add_custom_button(__("Print Label"), () => frm.print_doc());
	},
});
