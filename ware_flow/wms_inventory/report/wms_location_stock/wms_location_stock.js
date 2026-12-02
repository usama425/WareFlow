// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS Location Stock"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse" },
		{ fieldname: "zone", label: __("Zone"), fieldtype: "Link", options: "WMS Zone",
			get_query: () => ({ filters: { warehouse: frappe.query_report.get_filter_value("warehouse") } }) },
		{ fieldname: "location_type", label: __("Location Type"), fieldtype: "Select",
			options: ["", "Storage", "Pick Face", "Bulk", "Receiving", "Staging", "Packing", "Dock Door", "Quarantine", "Returns"] },
		{ fieldname: "location", label: __("Location contains"), fieldtype: "Data" },
		{ fieldname: "item_code", label: __("Item"), fieldtype: "Link", options: "Item" },
		{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
		{ fieldname: "batch_no", label: __("Batch"), fieldtype: "Link", options: "Batch" },
		{ fieldname: "reserved_only", label: __("Reserved for picks only"), fieldtype: "Check" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "days_left" && data.days_left !== null && data.days_left !== undefined) {
			const color = data.days_left < 0 ? "red" : data.days_left <= 30 ? "orange" : null;
			if (color) value = `<span style="color: var(--${color}-600); font-weight: 600">${value}</span>`;
		}
		return value;
	},
};
