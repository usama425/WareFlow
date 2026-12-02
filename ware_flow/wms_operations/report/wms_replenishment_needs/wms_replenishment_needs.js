// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS Replenishment Needs"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse" },
		{ fieldname: "zone", label: __("Zone"), fieldtype: "Link", options: "WMS Zone" },
		{ fieldname: "item_code", label: __("Item"), fieldtype: "Link", options: "Item" },
		{ fieldname: "needs_only", label: __("Only those needing stock"), fieldtype: "Check", default: 1 },
	],
	onload(report) {
		report.page.add_inner_button(__("Create Replenishment Tasks"), async () => {
			const warehouse = report.get_filter_value("warehouse");
			if (!warehouse) return frappe.msgprint(__("Choose a warehouse."));
			const n = await ware_flow.call("replenish_now", { warehouse });
			frappe.show_alert({ message: __("{0} task(s) created", [n || 0]), indicator: "green" });
			report.refresh();
		});
	},
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "state" && data.state && data.state !== __("OK")) {
			value = `<span style="color: var(--${data.on_hand > 0 ? "orange" : "red"}-600); font-weight: 600">${value}</span>`;
		}
		return value;
	},
};
