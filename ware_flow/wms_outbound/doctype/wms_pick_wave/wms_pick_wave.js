// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Pick Wave", {
	setup(frm) {
		frm.set_query("pack_station", () => ({ filters: { warehouse: frm.doc.warehouse, is_active: 1 } }));
		frm.set_query("sales_order", "orders", () => ({ filters: { docstatus: 1, status: ["in", ["To Deliver and Bill", "To Deliver"]] } }));
	},

	refresh(frm) {
		const draft = frm.doc.status === "Draft";
		// WareFlow maintains the pick lines; orders can only change while the wave is a draft
		frm.set_df_property("lines", "cannot_add_rows", true);
		frm.set_df_property("lines", "cannot_delete_rows", true);
		frm.set_df_property("orders", "cannot_add_rows", !draft);
		frm.set_df_property("orders", "cannot_delete_rows", !draft);
		if (frm.is_new()) return;
		if (draft) {
			frm.add_custom_button(__("Release"), async () => {
				const r = await ware_flow.call("release_wave", { wave: frm.doc.name }, { freeze: true, freeze_message: __("Allocating stock and planning the route...") });
				frappe.show_alert({ message: __("{0} picks, {1} m walk ({2}% shorter)", [r.lines, ware_flow.qty(r.distance), ware_flow.qty(r.saved)]), indicator: "green" });
				frm.reload_doc();
			}).addClass("btn-primary");
		} else {
			frm.add_custom_button(__("Pick List"), () => window.open(ware_flow.print_url(frm.doctype, frm.doc.name, "WMS Pick List")));
			frm.add_custom_button(__("Route on Map"), () => {
				frappe.route_options = { wave: frm.doc.name };
				frappe.set_route("wms-warehouse-map");
			});
		}
		if (!["Completed", "Cancelled"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Cancel Wave"), () =>
				frappe.confirm(__("Cancel this wave? Reserved stock is released; picked goods stay at the packing area."), async () => {
					await ware_flow.call("cancel_wave", { wave: frm.doc.name });
					frm.reload_doc();
				})
			);
		}
		if (frm.doc.route_distance) {
			frm.dashboard.set_headline(
				__("{0} m walk with {1}: {2}% shorter than picking order by order · about {3} minutes", [
					ware_flow.qty(frm.doc.route_distance),
					frm.doc.route_method || "",
					ware_flow.qty(frm.doc.distance_saved),
					Math.round(frm.doc.estimated_minutes || 0),
				])
			);
		}
	},
});
