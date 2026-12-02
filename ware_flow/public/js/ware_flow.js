// Shared desk helpers for WareFlow.
frappe.provide("ware_flow");

// Frappe 15 and later have doctype_subscribe on frappe.realtime; Frappe 14 has it on frappe.socketio
ware_flow.realtime_doctype = (action, doctype) => {
	const client = frappe.realtime.doctype_subscribe ? frappe.realtime : frappe.socketio;
	if (client && client.socket && client[`doctype_${action}`]) client[`doctype_${action}`](doctype);
};

ware_flow.COLORS = {
	Open: "orange",
	"In Progress": "blue",
	Done: "green",
	Cancelled: "gray",
	Draft: "gray",
	Released: "blue",
	Picking: "orange",
	Picked: "purple",
	Packing: "yellow",
	Packed: "cyan",
	Shipped: "green",
	Completed: "green",
	Pending: "gray",
	Allocated: "blue",
	Short: "red",
	Recount: "orange",
	"Pending Approval": "yellow",
	Posted: "green",
	Counted: "blue",
	Accepted: "green",
	Active: "green",
	Blocked: "red",
	Counting: "orange",
	Empty: "gray",
	Partial: "blue",
	Full: "red",
	"In Use": "blue",
	Closed: "gray",
	Scheduled: "blue",
	Arrived: "yellow",
	"No Show": "red",
	Resolved: "green",
	Dismissed: "gray",
	Ready: "green",
	"No Stock": "red",
	Urgent: "red",
	High: "orange",
	Normal: "blue",
	Low: "gray",
	OK: "green",
	Warning: "orange",
	Error: "red",
	A: "green",
	B: "blue",
	C: "gray",
};

ware_flow.e = (value) => frappe.utils.escape_html(value == null ? "" : String(value));

ware_flow.pill = (text, color) => {
	const c = color || ware_flow.COLORS[text] || "gray";
	return `<span class="indicator-pill ${c}">${ware_flow.e(__(text || ""))}</span>`;
};

ware_flow.indicator = (status, field = "status") => [__(status), ware_flow.COLORS[status] || "gray", `${field},=,${status}`];

ware_flow.qty = (value) => {
	const n = flt(value, 3);
	return Number.isInteger(n) ? String(n) : n.toFixed(3).replace(/0+$/, "").replace(/\.$/, "");
};

ware_flow.link = (doctype, name, label) =>
	`<a href="/desk/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${ware_flow.e(label || name)}</a>`;

// a print format in a new tab, ready to print
ware_flow.print_url = (doctype, name, format) =>
	`/printview?doctype=${encodeURIComponent(doctype)}&name=${encodeURIComponent(name)}&format=${encodeURIComponent(format)}&trigger_print=1`;

// ware_flow.api methods, resolving to r.message
ware_flow.call = (method, args, opts = {}) =>
	frappe
		.call(Object.assign({ method: method.includes(".") ? method : `ware_flow.api.${method}`, args: args || {} }, opts))
		.then((r) => r && r.message);

// a short beep (and a buzz on phones) so operators know a scan worked without looking
ware_flow.beep = (ok = true) => {
	if (ware_flow.muted) return;
	try {
		const Ctx = window.AudioContext || window.webkitAudioContext;
		if (!Ctx) return;
		const ctx = ware_flow._audio || (ware_flow._audio = new Ctx());
		const osc = ctx.createOscillator();
		const gain = ctx.createGain();
		osc.type = ok ? "sine" : "square";
		osc.frequency.value = ok ? 1046 : 196;
		gain.gain.value = 0.06;
		osc.connect(gain);
		gain.connect(ctx.destination);
		osc.start();
		osc.stop(ctx.currentTime + (ok ? 0.09 : 0.35));
		if (!ok && navigator.vibrate) navigator.vibrate([120, 60, 120]);
	} catch (e) {
		// no sound available
	}
};

// the camera as a barcode reader (Frappe's scanner dialog)
ware_flow.camera_scan = (callback) => {
	if (!frappe.ui.Scanner) {
		frappe.msgprint(__("The camera scanner isn't available in this browser."));
		return;
	}
	new frappe.ui.Scanner({
		dialog: true,
		multiple: false,
		on_scan(result) {
			const text = result && (result.decodedText || result.text || result);
			if (text) callback(String(text));
		},
	});
};

// pages listen to "wms_update" (published by ware_flow.utils.notify.publish) and reload, at most every 2 s
ware_flow.watch = (handler, warehouse_getter) => {
	let timer = null;
	const listener = (data) => {
		const wh = warehouse_getter ? warehouse_getter() : null;
		if (wh && data && data.warehouse && data.warehouse !== wh) return;
		clearTimeout(timer);
		timer = setTimeout(handler, 2000);
	};
	frappe.realtime.on("wms_update", listener);
	return () => {
		clearTimeout(timer);
		frappe.realtime.off("wms_update", listener);
	};
};

// the warehouse a user last worked in, per browser
ware_flow.default_warehouse = () => localStorage.getItem("ware_flow_warehouse") || "";
ware_flow.remember_warehouse = (warehouse) => warehouse && localStorage.setItem("ware_flow_warehouse", warehouse);

// Instant pop-up for supervisors (published by ware_flow.utils.notify.notify)
$(document).on("app_ready", function () {
	if (!frappe.realtime || ware_flow._listening) return;
	ware_flow._listening = true;
	frappe.realtime.on("wms_alert", (data) => {
		const link = data.doctype && data.name ? ` ${ware_flow.link(data.doctype, data.name, __("Open"))}` : "";
		frappe.show_alert({ message: ware_flow.e(data.subject) + link, indicator: "orange" }, 10);
	});
});
