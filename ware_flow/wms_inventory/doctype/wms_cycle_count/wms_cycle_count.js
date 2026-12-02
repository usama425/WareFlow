// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Cycle Count", {
	setup(frm) {
		frm.set_query("zone", () => ({ filters: { warehouse: frm.doc.warehouse } }));
		frm.set_query("location", "lines", () => ({ filters: { warehouse: frm.doc.warehouse } }));
	},

	refresh(frm) {
		const status = frm.doc.status;
		const draft = status === "Draft";
		frm.set_df_property("lines", "cannot_add_rows", !draft);
		frm.set_df_property("lines", "cannot_delete_rows", !draft);
		if (frm.is_new()) return;
		const action = (name, label, confirm) => async () => {
			const go = async () => {
				await ware_flow.call("count_action", { cycle_count: frm.doc.name, action: name }, { freeze: true });
				frm.reload_doc();
			};
			confirm ? frappe.confirm(confirm, go) : go();
		};
		if (draft) {
			frm.add_custom_button(__("Start Count"), action("start", null, __("Start counting? The locations are frozen for picking until the count is posted."))).addClass("btn-primary");
		}
		if (["In Progress", "Recount"].includes(status)) {
			frm.add_custom_button(__("Enter Counts"), () => ware_flow.enter_counts(frm)).addClass("btn-primary");
			frm.add_custom_button(__("Finish Counting"), action("complete"));
		}
		if (status === "Pending Approval" && frappe.user.has_role(["WMS Inventory Controller", "WMS Manager", "System Manager"])) {
			frm.add_custom_button(
				__("Approve and Post"),
				action("approve", null, __("Post the differences to ERPNext as a Stock Reconciliation ({0})?", [format_currency(frm.doc.variance_value)]))
			).addClass("btn-primary");
		}
		if (!["Posted", "Cancelled"].includes(status)) {
			frm.add_custom_button(__("Cancel Count"), action("cancel", null, __("Cancel this count and unfreeze its locations?")));
		}
		frm.add_custom_button(__("Count Sheet"), () => window.open(ware_flow.print_url(frm.doctype, frm.doc.name, "WMS Count Sheet")));
		if (!draft && frm.doc.total_lines) {
			frm.dashboard.set_headline(
				__("{0} of {1} lines counted · {2} with a difference · accuracy {3}%", [
					frm.doc.counted_lines || 0,
					frm.doc.total_lines,
					frm.doc.variance_lines || 0,
					flt(frm.doc.accuracy, 1),
				])
			);
		}
	},
});

frappe.provide("ware_flow");

// keying in a paper count sheet: one location at a time, through the same path as the handheld
ware_flow.enter_counts = async (frm) => {
	const queue = await ware_flow.call("count_queue", { warehouse: frm.doc.warehouse });
	const mine = (queue || []).find((c) => c.name === frm.doc.name);
	if (!mine || !mine.locations.length) return frappe.msgprint(__("Every location is counted: press Finish Counting."));
	const pick = new frappe.ui.Dialog({
		title: __("Enter counts"),
		fields: [{ fieldname: "location", fieldtype: "Select", label: __("Location"), options: mine.locations.join("\n"), reqd: 1 }],
		primary_action_label: __("Next"),
		primary_action: async (v) => {
			pick.hide();
			const r = await ware_flow.call("count_location", { cycle_count: frm.doc.name, location: v.location });
			const d = new frappe.ui.Dialog({
				title: __("Counted in {0}", [v.location]),
				size: "large",
				fields: [
					{
						fieldname: "rows",
						fieldtype: "Table",
						label: __("Items"),
						cannot_add_rows: false,
						in_place_edit: true,
						data: (r.lines || []).map((l) => ({ item_code: l.item_code, batch_no: l.batch_no, qty: 0 })),
						fields: [
							{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("Item"), in_list_view: 1, reqd: 1 },
							{ fieldname: "batch_no", fieldtype: "Link", options: "Batch", label: __("Batch"), in_list_view: 1 },
							{ fieldname: "qty", fieldtype: "Float", label: __("Counted"), in_list_view: 1 },
						],
					},
				],
				primary_action_label: __("Save"),
				primary_action: async (values) => {
					const res = await ware_flow.call("count_submit", { cycle_count: frm.doc.name, location: v.location, rows: values.rows || [], source: "Keyboard" });
					if (res && res.ok === false) return frappe.msgprint(res.message);
					d.hide();
					frm.reload_doc();
					if (res && res.pending) ware_flow.enter_counts(frm);
				},
			});
			d.show();
		},
	});
	pick.show();
};
