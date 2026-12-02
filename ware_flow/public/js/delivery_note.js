// WareFlow on ERPNext's Delivery Note: the location each row leaves from (empty = WareFlow picks, FEFO).
frappe.ui.form.on("Delivery Note", {
	setup(frm) {
		frm.set_query("wms_location", "items", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return { filters: { warehouse: row.warehouse } };
		});
	},

	refresh(frm) {
		if (frm.doc.wms_packing) {
			frm.add_custom_button(__("Packing"), () => frappe.set_route("Form", "WMS Packing", frm.doc.wms_packing), __("WareFlow"));
		}
	},
});
