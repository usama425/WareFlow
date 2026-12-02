// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS ABC Velocity"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse" },
		{ fieldname: "velocity_class", label: __("Class"), fieldtype: "Select", options: ["", "A", "B", "C"] },
		{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
	],
	onload(report) {
		report.page.add_inner_button(__("Recalculate Classes"), () =>
			frappe.call({ method: "ware_flow.api.refresh_velocity", freeze: true }).then(() => report.refresh())
		);
	},
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "velocity_class" && data.velocity_class) {
			value = ware_flow.pill(data.velocity_class);
		}
		if (data && column.fieldname === "advice" && data.advice) value = `<span style="color: var(--orange-600)">${value}</span>`;
		return value;
	},
};
