// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Pack Station", {
	setup(frm) {
		frm.set_query("packing_location", () => ({ filters: { warehouse: frm.doc.warehouse, location_type: ["in", ["Packing", "Staging"]] } }));
		frm.set_query("default_carton_type", () => ({ filters: { is_active: 1 } }));
	},

	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Open Pack Station"), () => {
			localStorage.setItem("ware_flow_station", frm.doc.name);
			frappe.set_route("wms-pack-station");
		});
	},
});
