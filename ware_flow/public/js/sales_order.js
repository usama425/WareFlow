// WareFlow on ERPNext's Sales Order: where the order is in the warehouse, and its pick wave.
frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		if (frm.doc.wms_status) {
			frm.dashboard.add_indicator(__("Warehouse: {0}", [__(frm.doc.wms_status)]), ware_flow.COLORS[frm.doc.wms_status] || "blue");
		}
		if (frm.doc.wms_wave) {
			frm.add_custom_button(__("Pick Wave"), () => frappe.set_route("Form", "WMS Pick Wave", frm.doc.wms_wave), __("WareFlow"));
		} else if (flt(frm.doc.per_delivered) < 100 && !["Closed", "On Hold"].includes(frm.doc.status) && frappe.user.has_role(["WMS Supervisor", "WMS Manager", "System Manager"])) {
			frm.add_custom_button(__("Plan a Wave"), () => {
				const warehouse = (frm.doc.items || []).map((i) => i.warehouse).find(Boolean) || frm.doc.set_warehouse;
				if (warehouse) ware_flow.remember_warehouse(warehouse);
				frappe.set_route("wms-wave-planner");
			}, __("WareFlow"));
		}
	},
});
