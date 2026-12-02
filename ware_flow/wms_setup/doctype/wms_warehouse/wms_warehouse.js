// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("WMS Warehouse", {
	setup(frm) {
		frm.set_query("warehouse", () => ({ filters: { is_group: 0 } }));
		["receiving_location", "packing_location", "default_location", "quarantine_location"].forEach((field) =>
			frm.set_query(field, () => ({ filters: { warehouse: frm.doc.name } }))
		);
	},

	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.enabled && frm.doc.activated_on) {
			frm.dashboard.set_headline_alert(
				__("WareFlow manages this warehouse since {0}: {1} locations, {2}% full.", [
					frappe.datetime.str_to_user(frm.doc.activated_on),
					frm.doc.location_count || 0,
					flt(frm.doc.fill_percent, 1),
				]),
				"green"
			);
		} else if (!frm.doc.enabled) {
			frm.dashboard.set_headline_alert(__("Disabled: ERPNext stock movements in this warehouse are not followed."), "orange");
		}
		frm.add_custom_button(__("Generate Locations"), () => ware_flow.generate_locations(frm), __("Set Up"));
		frm.add_custom_button(
			__("Sync with ERPNext"),
			() => {
				const d = new frappe.ui.Dialog({
					title: __("Sync with ERPNext"),
					fields: [
						{
							fieldtype: "HTML",
							options: `<p class="text-muted">${__(
								"Brings every location total in line with ERPNext's stock. Differences are booked on the unlocated-stock location."
							)}</p>`,
						},
						{ fieldname: "create_putaway", fieldtype: "Check", label: __("Create putaway tasks for unlocated stock") },
					],
					primary_action_label: __("Sync"),
					primary_action: async (v) => {
						d.hide();
						const r = await ware_flow.call(
							"activate_warehouse",
							{ warehouse: frm.doc.name, create_putaway: v.create_putaway ? 1 : 0 },
							{ freeze: true, freeze_message: __("Reading ERPNext's stock...") }
						);
						frappe.msgprint(__("{0} item(s) matched to ERPNext, {1} putaway task(s) created.", [r.items, r.putaway_tasks]));
						frm.reload_doc();
					},
				});
				d.show();
			},
			__("Set Up")
		);
		frm.add_custom_button(__("Warehouse Map"), () => {
			frappe.route_options = { warehouse: frm.doc.name };
			frappe.set_route("wms-warehouse-map");
		});
		frm.add_custom_button(__("Control Tower"), () => {
			ware_flow.remember_warehouse(frm.doc.name);
			frappe.set_route("wms-control-tower");
		});
		frm.add_custom_button(__("Locations"), () => frappe.set_route("List", "WMS Location", { warehouse: frm.doc.name }), __("View"));
		frm.add_custom_button(__("Stock by Location"), () => frappe.set_route("List", "WMS Location Stock", { warehouse: frm.doc.name }), __("View"));
		frm.add_custom_button(__("Stock Ledger"), () => frappe.set_route("List", "WMS Stock Ledger", { warehouse: frm.doc.name }), __("View"));
	},
});

frappe.provide("ware_flow");

ware_flow.generate_locations = (frm) => {
	const d = new frappe.ui.Dialog({
		title: __("Generate Locations"),
		fields: [
			{ fieldname: "aisles", fieldtype: "Data", label: __("Aisles"), reqd: 1, description: __("A-D, or A,C,F, or 1-12") },
			{ fieldname: "zone", fieldtype: "Link", label: __("Zone"), options: "WMS Zone", get_query: () => ({ filters: { warehouse: frm.doc.name } }) },
			{ fieldname: "location_type", fieldtype: "Select", label: __("Type"), options: "Storage\nPick Face\nBulk", default: "Storage" },
			{ fieldtype: "Column Break" },
			{ fieldname: "bay_from", fieldtype: "Int", label: __("Bays from"), default: 1 },
			{ fieldname: "bay_to", fieldtype: "Int", label: __("Bays to"), default: 10 },
			{ fieldname: "level_from", fieldtype: "Int", label: __("Levels from"), default: 1 },
			{ fieldname: "level_to", fieldtype: "Int", label: __("Levels to"), default: 3 },
			{ fieldname: "pick_face_levels", fieldtype: "Data", label: __("Pick face levels"), description: __("e.g. 1: the floor level is picked from") },
			{ fieldtype: "Section Break", label: __("Capacity of each location") },
			{ fieldname: "max_volume", fieldtype: "Float", label: __("Max volume (m³)") },
			{ fieldtype: "Column Break" },
			{ fieldname: "max_weight", fieldtype: "Float", label: __("Max weight (kg)") },
			{ fieldtype: "Column Break" },
			{ fieldname: "max_items", fieldtype: "Int", label: __("Max different items") },
		],
		primary_action_label: __("Generate"),
		primary_action: async (v) => {
			d.hide();
			const r = await ware_flow.call("generate_locations", Object.assign({ warehouse: frm.doc.name }, v), {
				freeze: true,
				freeze_message: __("Creating locations..."),
			});
			frappe.msgprint(__("{0} location(s) created, {1} already existed.", [r.created, r.skipped]));
			frm.reload_doc();
		},
	});
	d.show();
};
