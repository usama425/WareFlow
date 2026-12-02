// WareFlow on ERPNext's Warehouse: set the warehouse up for bin locations, or open it in WareFlow.
frappe.ui.form.on("Warehouse", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.is_group) return;
		if (!frappe.user.has_role(["WMS Manager", "WMS Supervisor", "System Manager", "Stock Manager"])) return;
		frappe.db.exists("WMS Warehouse", frm.doc.name).then((exists) => {
			if (exists) {
				frm.add_custom_button(__("Open in WareFlow"), () => frappe.set_route("Form", "WMS Warehouse", frm.doc.name), __("WareFlow"));
				frm.add_custom_button(__("Warehouse Map"), () => {
					frappe.route_options = { warehouse: frm.doc.name };
					frappe.set_route("wms-warehouse-map");
				}, __("WareFlow"));
			} else {
				frm.add_custom_button(__("Manage with WareFlow"), () => frappe.new_doc("WMS Warehouse", { warehouse: frm.doc.name }), __("WareFlow"));
			}
		});
	},
});
