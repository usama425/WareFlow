// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS Expiry Risk"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse" },
		{ fieldname: "days", label: __("Expiring within (days)"), fieldtype: "Int", default: 60 },
		{ fieldname: "zone", label: __("Zone"), fieldtype: "Link", options: "WMS Zone" },
		{ fieldname: "item_code", label: __("Item"), fieldtype: "Link", options: "Item" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && ["days_left", "status"].includes(column.fieldname)) {
			const color = data.days_left < 0 ? "red" : data.days_left <= 14 ? "orange" : null;
			if (color) value = `<span style="color: var(--${color}-600); font-weight: 600">${value}</span>`;
		}
		return value;
	},
};
