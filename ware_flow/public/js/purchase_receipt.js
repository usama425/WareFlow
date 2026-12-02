// WareFlow on ERPNext's Purchase Receipt: choose a location per row (empty = the receiving dock and a putaway
// task), and see the putaway tasks the receipt created.
frappe.ui.form.on("Purchase Receipt", {
	setup(frm) {
		frm.set_query("wms_location", "items", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return { filters: { warehouse: row.warehouse, status: ["!=", "Blocked"] } };
		});
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		if (!frappe.user.has_role(["WMS Manager", "WMS Supervisor", "WMS Operator", "WMS Inventory Controller", "Stock Manager", "System Manager"])) return;
		frm.add_custom_button(
			__("Putaway Tasks"),
			() => frappe.set_route("List", "WMS Putaway Task", { voucher_type: "Purchase Receipt", voucher_no: frm.doc.name }),
			__("WareFlow")
		);
	},
});
