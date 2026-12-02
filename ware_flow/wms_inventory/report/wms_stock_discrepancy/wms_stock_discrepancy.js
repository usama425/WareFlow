// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.query_reports["WMS Stock Discrepancy"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "WMS Warehouse", reqd: 1 },
		{ fieldname: "differences_only", label: __("Differences only"), fieldtype: "Check", default: 1 },
	],
	onload(report) {
		report.page.add_inner_button(__("Match to ERPNext"), () => {
			const warehouse = report.get_filter_value("warehouse");
			if (!warehouse) return frappe.msgprint(__("Choose a warehouse."));
			frappe.confirm(
				__("Book every difference on the unlocated-stock location of {0}, so the locations add up to ERPNext again?", [warehouse]),
				async () => {
					const r = await ware_flow.call("sync_warehouse", { warehouse }, { freeze: true });
					frappe.show_alert({ message: __("{0} item(s) matched", [Object.keys(r || {}).length]), indicator: "green" });
					report.refresh();
				}
			);
		});
	},
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && ["difference", "difference_value", "status"].includes(column.fieldname) && Math.abs(flt(data.difference)) > 0.000001) {
			value = `<span style="color: var(--red-600); font-weight: 600">${value}</span>`;
		}
		return value;
	},
};
