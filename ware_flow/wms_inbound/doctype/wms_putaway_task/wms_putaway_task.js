// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Putaway Task", {
	refresh(frm) {
		if (frm.is_new() || !["Open", "In Progress"].includes(frm.doc.status)) return;
		frm.add_custom_button(__("Complete"), () => {
			const d = new frappe.ui.Dialog({
				title: __("Put away {0}", [frm.doc.item_code]),
				fields: [
					{
						fieldname: "location",
						fieldtype: "Link",
						label: __("Put in"),
						options: "WMS Location",
						reqd: 1,
						default: frm.doc.suggested_location,
						get_query: () => ({ filters: { warehouse: frm.doc.warehouse, status: "Active", location_type: ["in", ["Storage", "Pick Face", "Bulk", "Quarantine"]] } }),
					},
					{ fieldname: "qty", fieldtype: "Float", label: __("Quantity"), default: frm.doc.qty },
					{
						fieldname: "override_reason",
						fieldtype: "Select",
						label: __("Why not the suggested location?"),
						options: "\nSuggested Location Full\nSuggested Location Blocked\nCloser Location\nItem Already There\nOther",
						depends_on: `eval:doc.location && doc.location != ${JSON.stringify(frm.doc.suggested_location || "")} && ${frm.doc.suggested_location ? "true" : "false"}`,
					},
					{ fieldname: "notes", fieldtype: "Small Text", label: __("Notes") },
				],
				primary_action_label: __("Complete"),
				primary_action: async (v) => {
					await ware_flow.call("complete_putaway", { task: frm.doc.name, location: v.location, qty: v.qty, override_reason: v.override_reason, notes: v.notes });
					d.hide();
					frm.reload_doc();
				},
			});
			d.show();
		}).addClass("btn-primary");
		frm.add_custom_button(__("Cancel Task"), () =>
			frappe.confirm(__("Cancel this putaway? The goods stay at {0}.", [frm.doc.from_location]), async () => {
				await ware_flow.call("cancel_task", { doctype: frm.doctype, name: frm.doc.name });
				frm.reload_doc();
			})
		);
	},
});
