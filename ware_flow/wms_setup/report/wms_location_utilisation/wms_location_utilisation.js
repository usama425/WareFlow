// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS Location Utilisation"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse" },
		{ fieldname: "group_by", label: __("Group By"), fieldtype: "Select", options: ["Zone", "Aisle", "Location Type", "Level", "Warehouse"], default: "Zone" },
		{ fieldname: "zone", label: __("Zone"), fieldtype: "Link", options: "WMS Zone" },
		{ fieldname: "location_type", label: __("Location Type"), fieldtype: "Select", options: ["", "Storage", "Pick Face", "Bulk"] },
	],
};
