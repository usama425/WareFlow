// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS Wave Summary"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse" },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -30) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: ["", "Draft", "Released", "Picking", "Picked", "Packing", "Completed", "Cancelled"] },
		{ fieldname: "assigned_to", label: __("Picker"), fieldtype: "Link", options: "User" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "status" && data.status) value = ware_flow.pill(data.status);
		if (data && column.fieldname === "short_lines" && data.short_lines) value = `<span style="color: var(--red-600); font-weight: 600">${value}</span>`;
		return value;
	},
};
