// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Putaway Rule", {
	setup(frm) {
		frm.set_query("target_zone", () => ({ filters: { warehouse: frm.doc.warehouse } }));
	},
});
