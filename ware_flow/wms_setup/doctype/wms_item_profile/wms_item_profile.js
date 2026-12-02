// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Item Profile", {
	setup(frm) {
		frm.set_query("location", "slots", () => ({ filters: { location_type: "Pick Face" } }));
	},

	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Stock by Location"), () => frappe.set_route("List", "WMS Location Stock", { item_code: frm.doc.name }));
		frm.add_custom_button(__("Item"), () => frappe.set_route("Form", "Item", frm.doc.name));
		if (frm.doc.velocity_class) {
			frm.dashboard.set_headline(
				__("Class {0}: {1} picks in the last period, last picked {2}.", [
					frm.doc.velocity_class,
					frm.doc.picks_90d || 0,
					frm.doc.last_picked_on ? frappe.datetime.str_to_user(frm.doc.last_picked_on) : __("never"),
				])
			);
		}
	},
});
