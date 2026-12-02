// WareFlow on ERPNext's Item: its WMS profile (sizes, storage class, pick faces) and where it is stored.
frappe.ui.form.on("Item", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.is_stock_item) return;
		// only WareFlow's roles can read the WMS records
		if (!frappe.user.has_role(["WMS Manager", "WMS Supervisor", "WMS Operator", "WMS Inventory Controller", "Stock Manager", "System Manager"])) return;
		frappe.db.exists("WMS Item Profile", frm.doc.name).then((exists) => {
			frm.add_custom_button(
				exists ? __("WMS Profile") : __("Create WMS Profile"),
				() => (exists ? frappe.set_route("Form", "WMS Item Profile", frm.doc.name) : frappe.new_doc("WMS Item Profile", { item_code: frm.doc.name })),
				__("WareFlow")
			);
		});
		frm.add_custom_button(__("Stock by Location"), () => frappe.set_route("List", "WMS Location Stock", { item_code: frm.doc.name }), __("WareFlow"));
	},
});
