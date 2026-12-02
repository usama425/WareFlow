// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS Count Accuracy"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse" },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -90) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "group_by", label: __("Group By"), fieldtype: "Select", options: ["Count", "Zone", "Count Type", "Counter", "Month"], default: "Count" },
		{ fieldname: "count_type", label: __("Count Type"), fieldtype: "Select", options: ["", "Locations", "Zone", "Item", "Velocity Class", "Exception"] },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && ["exact_percent", "tolerance_accuracy"].includes(column.fieldname) && data[column.fieldname] !== null) {
			const v = flt(data[column.fieldname]);
			const color = v >= 98 ? "green" : v >= 90 ? "orange" : "red";
			value = `<span style="color: var(--${color}-600); font-weight: 600">${value}</span>`;
		}
		return value;
	},
};
