// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Location", {
	setup(frm) {
		frm.set_query("zone", () => ({ filters: { warehouse: frm.doc.warehouse } }));
		frm.set_query("warehouse", () => ({ filters: { is_group: 0 } }));
	},

	refresh(frm) {
		if (frm.is_new()) return;
		frm.set_df_property("location_code", "read_only", 1);
		frm.add_custom_button(__("Print Label"), () => frm.print_doc());
		frm.add_custom_button(__("Stock Here"), () => frappe.set_route("List", "WMS Location Stock", { location: frm.doc.name }), __("View"));
		frm.add_custom_button(__("Movements"), () => frappe.set_route("List", "WMS Stock Ledger", { location: frm.doc.name }), __("View"));
		frm.add_custom_button(__("On the Map"), () => {
			frappe.route_options = { warehouse: frm.doc.warehouse };
			frappe.set_route("wms-warehouse-map");
		}, __("View"));
		if (frm.doc.qty_on_hand) {
			frm.dashboard.set_headline(
				__("{0} units of {1} item(s) · {2}% full", [ware_flow.qty(frm.doc.qty_on_hand), frm.doc.item_count, flt(frm.doc.fill_percent, 1)])
			);
		}
	},
});
