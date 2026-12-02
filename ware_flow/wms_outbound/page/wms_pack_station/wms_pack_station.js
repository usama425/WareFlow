// Pack Station: scan a tote or an order, scan each item into a carton, weigh and close the cartons, and finish
// the order: WareFlow creates the Delivery Note and the shipping labels.
frappe.pages["wms-pack-station"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Pack Station"), single_column: true });
	wrapper.pack_station = new ware_flow.PackStation(page);
};

frappe.pages["wms-pack-station"].on_page_show = function (wrapper) {
	wrapper.pack_station && wrapper.pack_station.show();
};

frappe.pages["wms-pack-station"].on_page_hide = function (wrapper) {
	wrapper.pack_station && wrapper.pack_station.hide();
};

frappe.provide("ware_flow");

ware_flow.PackStation = class PackStation {
	constructor(page) {
		this.page = page;
		this.station_field = page.add_field({
			fieldname: "station",
			label: __("Pack Station"),
			fieldtype: "Link",
			options: "WMS Pack Station",
			get_query: () => ({ filters: { is_active: 1 } }),
			change: () => {
				const value = this.station_field.get_value();
				if (value === this.station) return;
				this.station = value;
				localStorage.setItem("ware_flow_station", value || "");
				this.close_packing();
			},
		});
		page.set_primary_action(__("Refresh"), () => this.refresh(), "refresh");
		this.$root = $(`
			<div class="wf-pack">
				<div class="wf-pack__side">
					<h5>${__("Waiting to pack")}</h5><div class="wf-pack__waiting"></div>
					<h5>${__("Being packed")}</h5><div class="wf-pack__busy"></div>
				</div>
				<div class="wf-pack__main">
					<form class="wf-scanbox" autocomplete="off">
						<input class="form-control wf-scan-input" spellcheck="false" placeholder="${__("Scan a tote or an order to start")}" aria-label="${__("Barcode")}">
						<button type="submit" class="btn btn-primary">${__("Go")}</button>
						<button type="button" class="btn btn-default wf-camera">${__("Camera")}</button>
					</form>
					<div class="wf-msg" role="status" aria-live="polite"></div>
					<div class="wf-pack__packing"></div>
				</div>
			</div>`).appendTo(page.main);
		this.$input = this.$root.find(".wf-scan-input");
		this.$msg = this.$root.find(".wf-msg");
		this.$packing = this.$root.find(".wf-pack__packing");
		this.$root.find(".wf-scanbox").on("submit", (e) => {
			e.preventDefault();
			const raw = (this.$input.val() || "").trim();
			this.$input.val("");
			if (raw) this.on_scan(raw);
		});
		this.$root.find(".wf-camera").on("click", () => ware_flow.camera_scan((raw) => this.on_scan(raw)));
		this.$root.on("click", "[data-open]", (e) => this.open($(e.currentTarget).attr("data-open")));
		this.$root.on("click", "[data-action]", (e) => {
			const fn = this[`on_${$(e.currentTarget).attr("data-action")}`];
			if (fn) fn.call(this, $(e.currentTarget).attr("data-value"));
		});
	}

	show() {
		if (!this.station) {
			const remembered = localStorage.getItem("ware_flow_station");
			if (remembered) {
				this.station = remembered;
				this.station_field.set_value(remembered);
			}
		}
		this.refresh();
		this.stop_watch = ware_flow.watch(() => this.refresh_queue());
		this.focus();
	}

	hide() {
		this.stop_watch && this.stop_watch();
	}

	focus() {
		setTimeout(() => {
			if (!$(".modal.show").length && !this.$root.find(".wf-pack__packing input:focus").length) this.$input.trigger("focus");
		}, 60);
	}

	say(message, ok = true) {
		this.$msg.removeClass("ok error").addClass(ok ? "ok" : "error").html(ware_flow.e(message)).show();
		ware_flow.beep(ok);
	}

	async refresh() {
		await this.refresh_queue();
		if (this.packing) await this.load_packing();
	}

	async refresh_queue() {
		if (!this.station) {
			this.$root.find(".wf-pack__waiting").html(`<div class="wf-empty">${__("Choose your pack station.")}</div>`);
			this.$root.find(".wf-pack__busy").empty();
			return;
		}
		const q = (await ware_flow.call("pack_queue", { station: this.station })) || {};
		this.$root.find(".wf-pack__waiting").html(
			(q.waiting || [])
				.map(
					(o) => `<button type="button" class="wf-row" data-open="${ware_flow.e(o.sales_order)}">
						<span class="wf-row__main"><b>${ware_flow.e(o.sales_order)}</b><small>${ware_flow.e(o.customer_name || "")} · ${ware_flow.e(o.wave)}</small></span>
						<span class="wf-row__side">${ware_flow.pill(o.status)}${o.priority !== "Normal" ? ware_flow.pill(o.priority) : ""}</span></button>`
				)
				.join("") || `<div class="wf-empty">${__("Nothing waiting.")}</div>`
		);
		this.$root.find(".wf-pack__busy").html(
			(q.packing || [])
				.map(
					(p) => `<button type="button" class="wf-row" data-open="${ware_flow.e(p.name)}">
						<span class="wf-row__main"><b>${ware_flow.e(p.sales_order)}</b><small>${ware_flow.e(p.customer_name || "")}</small></span>
						<span class="wf-row__side">${ware_flow.qty(p.packed_qty)} / ${ware_flow.qty(p.total_qty)}</span></button>`
				)
				.join("") || `<div class="wf-empty">${__("None.")}</div>`
		);
	}

	async open(ref) {
		if (!this.station) return this.say(__("Choose your pack station first"), false);
		const r = await ware_flow.call("pack_open", { station: this.station, ref });
		if (!r || r.ok === false) return this.say((r && r.message) || __("That didn't work."), false);
		this.packing = r.packing;
		this.say(__("Packing {0}", [r.packing]));
		await this.load_packing();
		this.refresh_queue();
	}

	close_packing() {
		this.packing = null;
		this.state = null;
		this.$packing.empty();
		this.$input.attr("placeholder", __("Scan a tote or an order to start"));
		this.refresh_queue();
	}

	async load_packing() {
		this.state = await ware_flow.call("pack_state", { packing_name: this.packing });
		this.render();
	}

	on_scan(raw) {
		if (!this.packing || !this.state || this.state.doc.status !== "Packing") return this.open(raw);
		this.pack(raw);
	}

	async pack(raw) {
		const r = await ware_flow.call("pack_scan", { packing_name: this.packing, raw, carton_no: this.state.carton, source: "Scanner" });
		if (!r || r.ok === false) return this.say((r && r.message) || __("That didn't work."), false);
		this.say(__("{0} into carton {1} ({2} of {3})", [r.item_code, r.carton_no, ware_flow.qty(r.packed_qty), ware_flow.qty(r.qty)]));
		await this.load_packing();
		if (r.done) this.say(__("Everything is packed: close the carton and finish the order"));
	}

	render() {
		const st = this.state;
		const doc = st.doc;
		const done = doc.status !== "Packing";
		const cartons = {};
		(doc.packages || []).forEach((p) => (cartons[p.carton_no] = p));
		const items = (doc.items || [])
			.map((i) => {
				const complete = flt(i.packed_qty) >= flt(i.qty);
				return `<tr class="${complete ? "done" : ""}">
					<td><b>${ware_flow.e(i.item_code)}</b> <small>${ware_flow.e(i.item_name || "")}</small>${i.batch_no ? `<br><small>${__("Batch")} ${ware_flow.e(i.batch_no)}</small>` : ""}</td>
					<td class="text-right">${ware_flow.qty(i.packed_qty)} / ${ware_flow.qty(i.qty)}</td>
					<td class="text-center">${cint(i.carton_no) || ""}</td>
					<td class="text-right">${!done && !complete ? `<button type="button" class="btn btn-xs btn-default" data-action="pack_one" data-value="${ware_flow.e(i.item_code)}">+1</button>` : ""}</td>
				</tr>`;
			})
			.join("");
		const packages = (doc.packages || [])
			.map(
				(p) => `<li>${__("Carton {0}", [p.carton_no])}: ${ware_flow.e(p.carton_type || "")} · ${ware_flow.qty(p.units)} ${__("units")} ·
					${ware_flow.qty(p.weight)} kg ${p.weight_ok ? "" : ware_flow.pill(__("check weight"), "red")}${p.tracking_no ? " · " + ware_flow.e(p.tracking_no) : ""}</li>`
			)
			.join("");
		const suggestion = (st.suggestion || []).length
			? `<div class="wf-muted">${__("Suggested cartons")}: ${st.suggestion.map((c) => ware_flow.e(c.carton || c.name || "")).filter(Boolean).join(", ")}</div>`
			: "";
		this.$input.attr("placeholder", done ? __("Scan the next tote or order") : __("Scan each item into carton {0}", [st.carton]));
		this.$packing.html(`
			<div class="wf-card">
				<div class="wf-pack__head">
					<div><div class="wf-label">${__("Order")}</div><div class="wf-big">${ware_flow.e(doc.sales_order)}</div>
						<div class="wf-muted">${ware_flow.e(doc.customer_name || "")}</div></div>
					<div><div class="wf-label">${__("Ship to")}</div><div class="wf-address">${ware_flow.e(doc.shipping_address || "")}</div></div>
					<div>${ware_flow.pill(doc.status)}${done ? "" : `<div class="wf-label">${__("Carton")}</div><div class="wf-big">${st.carton}</div>`}</div>
				</div>
				${suggestion}
				<table class="table table-condensed wf-pack__items">
					<thead><tr><th>${__("Item")}</th><th class="text-right">${__("Packed")}</th><th class="text-center">${__("Carton")}</th><th></th></tr></thead>
					<tbody>${items}</tbody>
				</table>
				${packages ? `<div class="wf-label">${__("Cartons")}</div><ul class="wf-plain">${packages}</ul>` : ""}
				<div class="wf-actions">
					${
						done
							? `${doc.delivery_note ? ware_flow.link("Delivery Note", doc.delivery_note, __("Delivery Note {0}", [doc.delivery_note])) : ""}
								<a class="btn btn-default btn-sm" target="_blank" rel="noopener" href="${ware_flow.print_url("WMS Packing", doc.name, "WMS Shipping Label")}">${__("Print labels")}</a>
								<a class="btn btn-default btn-sm" target="_blank" rel="noopener" href="${ware_flow.print_url("WMS Packing", doc.name, "WMS Packing List")}">${__("Print packing list")}</a>
								<button type="button" class="btn btn-primary btn-sm" data-action="next">${__("Next order")}</button>`
							: `<button type="button" class="btn btn-default btn-sm" data-action="close_carton">${__("Close carton {0}", [st.carton])}</button>
								<button type="button" class="btn btn-primary btn-sm" data-action="complete">${__("Finish order")}</button>`
					}
				</div>
			</div>`);
		this.focus();
	}

	on_pack_one(item_code) {
		this.pack(item_code);
	}

	on_next() {
		this.close_packing();
		this.focus();
	}

	on_close_carton() {
		const st = this.state;
		const d = new frappe.ui.Dialog({
			title: __("Close carton {0}", [st.carton]),
			fields: [
				{
					fieldname: "carton_type",
					fieldtype: "Select",
					label: __("Carton"),
					options: ["", ...(st.cartons || [])].join("\n"),
					description: __("Empty: the station's usual carton"),
				},
				{ fieldname: "weight", fieldtype: "Float", label: __("Weight (kg)"), reqd: st.weigh ? 1 : 0 },
				{ fieldname: "tracking_no", fieldtype: "Data", label: __("Tracking number") },
			],
			primary_action_label: __("Close"),
			primary_action: async (v) => {
				const r = await ware_flow.call("pack_close_carton", {
					packing_name: this.packing,
					carton_no: st.carton,
					carton_type: v.carton_type || null,
					// 0 or empty means not weighed
					weight: flt(v.weight) > 0 ? v.weight : null,
					tracking_no: v.tracking_no || null,
				});
				d.hide();
				if (!r) return;
				this.say(
					r.weight_ok ? __("Carton {0} closed", [r.carton_no]) : __("Carton {0} weighs more or less than expected ({1} kg): check it", [r.carton_no, r.expected_weight]),
					r.weight_ok
				);
				await this.load_packing();
			},
		});
		d.show();
	}

	async on_complete() {
		const r = await ware_flow.call("pack_complete", { packing_name: this.packing });
		if (!r) return;
		this.say(__("Order finished: Delivery Note {0}", [r.delivery_note]));
		await this.load_packing();
		this.refresh_queue();
	}
};
