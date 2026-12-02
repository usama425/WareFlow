// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Packing", {
	refresh(frm) {
		frm.set_df_property("items", "cannot_add_rows", true);
		frm.set_df_property("items", "cannot_delete_rows", true);
		frm.set_df_property("packages", "cannot_add_rows", true);
		frm.set_df_property("packages", "cannot_delete_rows", true);
		if (frm.is_new()) return;
		if (frm.doc.status === "Packing") {
			frm.add_custom_button(__("Continue at the Pack Station"), () => {
				if (frm.doc.pack_station) localStorage.setItem("ware_flow_station", frm.doc.pack_station);
				frappe.set_route("wms-pack-station");
			}).addClass("btn-primary");
		}
		frm.add_custom_button(__("Shipping Labels"), () => window.open(ware_flow.print_url(frm.doctype, frm.doc.name, "WMS Shipping Label")), __("Print"));
		frm.add_custom_button(__("Packing List"), () => window.open(ware_flow.print_url(frm.doctype, frm.doc.name, "WMS Packing List")), __("Print"));
	},
});
