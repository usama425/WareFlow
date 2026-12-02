// WareFlow on ERPNext's Stock Entry: the locations goods leave from and arrive in.
frappe.ui.form.on("Stock Entry", {
	setup(frm) {
		frm.set_query("wms_source_location", "items", (doc, cdt, cdn) => ({ filters: { warehouse: locals[cdt][cdn].s_warehouse } }));
		frm.set_query("wms_target_location", "items", (doc, cdt, cdn) => ({
			filters: { warehouse: locals[cdt][cdn].t_warehouse, status: ["!=", "Blocked"] },
		}));
	},
});
