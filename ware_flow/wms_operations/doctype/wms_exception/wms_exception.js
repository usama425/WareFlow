// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Exception", {
	setup(frm) {
		frm.set_query("location", () => ({ filters: { warehouse: frm.doc.warehouse } }));
	},

	refresh(frm) {
		if (frm.is_new() || !["Open", "In Progress"].includes(frm.doc.status)) return;
		const act = (action, extra) => async () => {
			const name = await ware_flow.call("exception_action", Object.assign({ name: frm.doc.name, action }, extra || {}));
			frappe.show_alert({ message: __("Created {0}", [name]), indicator: "green" });
			frm.reload_doc();
		};
		if (frm.doc.location) frm.add_custom_button(__("Count the Location"), act("count"), __("Follow Up"));
		if (frm.doc.location && frm.doc.item_code) frm.add_custom_button(__("Move to Quarantine"), act("quarantine"), __("Follow Up"));
		frm.add_custom_button(__("Resolve"), () => {
			frappe.prompt(
				[
					{
						fieldname: "resolution",
						fieldtype: "Select",
						label: __("Resolution"),
						reqd: 1,
						options: "Recounted\nMoved to Quarantine\nCorrected in ERPNext\nWritten Off\nNo Action Needed",
					},
					{ fieldname: "notes", fieldtype: "Small Text", label: __("Notes") },
				],
				async (v) => {
					await ware_flow.call("resolve_exception", { name: frm.doc.name, resolution: v.resolution, notes: v.notes });
					frm.reload_doc();
				},
				__("Resolve {0}", [frm.doc.name]),
				__("Resolve")
			);
		}).addClass("btn-primary");
	},
});
