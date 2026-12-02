// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Dock Appointment", {
	setup(frm) {
		frm.set_query("dock_door", () => ({ filters: { warehouse: frm.doc.warehouse, location_type: ["in", ["Dock Door", "Receiving", "Staging"]] } }));
		frm.set_query("wave", () => ({ filters: { warehouse: frm.doc.warehouse } }));
	},

	scheduled_start(frm) {
		if (frm.doc.scheduled_start && !frm.doc.scheduled_end) {
			frm.set_value("scheduled_end", moment(frm.doc.scheduled_start).add(1, "hours").format("YYYY-MM-DD HH:mm:ss"));
		}
	},

	refresh(frm) {
		if (frm.is_new()) return;
		const next = { Scheduled: ["Arrived", "No Show", "Cancelled"], Arrived: ["In Progress", "Completed", "Cancelled"], "In Progress": ["Completed"] };
		(next[frm.doc.status] || []).forEach((status) => {
			frm.add_custom_button(__(status), async () => {
				await ware_flow.call("dock_status", { appointment: frm.doc.name, status });
				frm.reload_doc();
			}, __("Set Status"));
		});
		if (frm.doc.late_minutes > 0) frm.dashboard.set_headline(__("Arrived {0} minutes late.", [frm.doc.late_minutes]));
	},
});
