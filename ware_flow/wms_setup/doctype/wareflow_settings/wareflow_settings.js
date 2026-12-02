// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WareFlow Settings", {
	setup(frm) {
		frm.set_query("default_warehouse", () => ({ filters: { wms_enabled: 1 } }));
	},

	refresh(frm) {
		frm.add_custom_button(__("Load Sample Data"), () => {
			frappe.confirm(
				__("Create a sample distribution centre with locations, items, stock, orders, a released wave and a count? It needs ERPNext's setup wizard to have run."),
				async () => {
					const r = await ware_flow.call("load_sample_data", {}, { freeze: true, freeze_message: __("Setting up the sample warehouse...") });
					frappe.msgprint(
						__("Created {0} with {1} locations, {2} orders and wave {3}.", [r.warehouse, r.locations, r.orders, r.wave])
					);
				}
			);
		});
		frm.add_custom_button(__("Open Scanner"), () => frappe.set_route("wms-scanner"));
	},
});
