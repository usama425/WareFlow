// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Move Task", {
	setup(frm) {
		["from_location", "to_location"].forEach((field) =>
			frm.set_query(field, () => ({ filters: { warehouse: frm.doc.warehouse, status: ["!=", "Blocked"] } }))
		);
		frm.set_query("batch_no", () => ({ filters: { item: frm.doc.item_code } }));
	},

	refresh(frm) {
		if (frm.is_new() || !["Open", "In Progress"].includes(frm.doc.status)) return;
		frm.add_custom_button(__("Complete"), () => {
			frappe.prompt(
				[{ fieldname: "qty", fieldtype: "Float", label: __("Quantity moved"), default: frm.doc.qty, reqd: 1 }],
				async (v) => {
					await ware_flow.call("complete_move", { task: frm.doc.name, qty: v.qty });
					frm.reload_doc();
				},
				__("Moved to {0}", [frm.doc.to_location]),
				__("Complete")
			);
		}).addClass("btn-primary");
		frm.add_custom_button(__("Cancel Task"), () =>
			frappe.confirm(__("Cancel this move?"), async () => {
				await ware_flow.call("cancel_task", { doctype: frm.doctype, name: frm.doc.name });
				frm.reload_doc();
			})
		);
	},
});
