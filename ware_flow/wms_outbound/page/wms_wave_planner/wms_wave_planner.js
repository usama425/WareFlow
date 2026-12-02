// Wave Planner: choose the Sales Orders to pick together, see whether their stock is in the locations, create
// and release waves (WareFlow allocates the stock and plans the walking route), and follow the open waves.
frappe.pages["wms-wave-planner"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Wave Planner"), single_column: true });
	wrapper.wave_planner = new ware_flow.WavePlanner(page);
};

frappe.pages["wms-wave-planner"].on_page_show = function (wrapper) {
	wrapper.wave_planner && wrapper.wave_planner.show();
};

frappe.pages["wms-wave-planner"].on_page_hide = function (wrapper) {
	wrapper.wave_planner && wrapper.wave_planner.hide();
};

frappe.provide("ware_flow");

ware_flow.WavePlanner = class WavePlanner {
	constructor(page) {
		this.page = page;
		this.selected = new Set();
		this.fields = {
			warehouse: page.add_field({
				fieldname: "warehouse",
				label: __("Warehouse"),
				fieldtype: "Link",
				options: "WMS Warehouse",
				get_query: () => ({ filters: { enabled: 1 } }),
				change: () => this.on_warehouse(),
			}),
			up_to: page.add_field({
				fieldname: "up_to",
				label: __("Due by"),
				fieldtype: "Date",
				default: frappe.datetime.add_days(frappe.datetime.get_today(), 7),
				change: () => this.load_candidates(),
			}),
			customer: page.add_field({
				fieldname: "customer",
				label: __("Customer"),
				fieldtype: "Link",
				options: "Customer",
				change: () => this.load_candidates(),
			}),
		};
		page.set_primary_action(__("Refresh"), () => this.refresh(), "refresh");
		page.add_inner_button(__("All Waves"), () => frappe.set_route("List", "WMS Pick Wave"));
		this.$root = $(`
			<div class="wf-planner">
				<div class="wf-planner__orders wf-card">
					<div class="wf-planner__bar">
						<label class="wf-check"><input type="checkbox" class="wf-select-all"> ${__("Select all ready")}</label>
						<span class="wf-planner__count text-muted"></span>
					</div>
					<div class="wf-planner__table"></div>
				</div>
				<div class="wf-planner__form wf-card">
					<h5>${__("New wave")}</h5>
					<div class="wf-planner__fields"></div>
					<div class="wf-actions">
						<button type="button" class="btn btn-default btn-sm" data-action="create">${__("Create draft")}</button>
						<button type="button" class="btn btn-primary btn-sm" data-action="release_new">${__("Create and release")}</button>
					</div>
				</div>
				<div class="wf-planner__waves wf-card"><h5>${__("Open waves")}</h5><div class="wf-planner__wave-list"></div></div>
			</div>`).appendTo(page.main);
		this.form = new frappe.ui.FieldGroup({
			fields: [
				{ fieldname: "pack_station", fieldtype: "Link", label: __("Pack Station"), options: "WMS Pack Station",
					get_query: () => ({ filters: { warehouse: this.warehouse, is_active: 1 } }) },
				{ fieldname: "carrier", fieldtype: "Link", label: __("Carrier"), options: "WMS Carrier", get_query: () => ({ filters: { is_active: 1 } }) },
				{ fieldname: "priority", fieldtype: "Select", label: __("Priority"), options: "Low\nNormal\nHigh\nUrgent", default: "Normal" },
				{ fieldname: "wave_type", fieldtype: "Select", label: __("Wave Type"), options: "Batch\nDiscrete", default: "Batch",
					description: __("Batch: one picker collects every order of the wave in one walk.") },
				{ fieldname: "assigned_to", fieldtype: "Link", label: __("Picker"), options: "User" },
				{ fieldname: "planned_date", fieldtype: "Date", label: __("Pick on"), default: frappe.datetime.get_today() },
			],
			body: this.$root.find(".wf-planner__fields"),
		});
		this.form.make();
		this.$root.on("change", ".wf-order", (e) => {
			const name = $(e.currentTarget).attr("data-name");
			e.currentTarget.checked ? this.selected.add(name) : this.selected.delete(name);
			this.update_count();
		});
		this.$root.on("change", ".wf-select-all", (e) => {
			(this.orders || []).forEach((o) => {
				if (o.readiness === "Ready") e.currentTarget.checked ? this.selected.add(o.name) : this.selected.delete(o.name);
			});
			this.render_orders();
		});
		this.$root.on("click", "[data-action]", (e) => {
			const $el = $(e.currentTarget);
			const fn = this[`on_${$el.attr("data-action")}`];
			if (fn) fn.call(this, $el.attr("data-value"));
		});
	}

	show() {
		if (!this.warehouse) {
			const remembered = ware_flow.default_warehouse();
			if (remembered) this.fields.warehouse.set_value(remembered);
		}
		this.refresh();
		this.stop_watch = ware_flow.watch(() => this.load_waves(), () => this.warehouse);
	}

	hide() {
		this.stop_watch && this.stop_watch();
	}

	on_warehouse() {
		const value = this.fields.warehouse.get_value();
		if (value === this.warehouse) return;
		this.warehouse = value;
		ware_flow.remember_warehouse(value);
		this.selected.clear();
		this.refresh();
	}

	refresh() {
		this.load_candidates();
		this.load_waves();
	}

	async load_candidates() {
		if (!this.warehouse) {
			this.$root.find(".wf-planner__table").html(`<div class="wf-empty">${__("Choose a warehouse.")}</div>`);
			return;
		}
		this.orders = await ware_flow.call("wave_candidates", {
			warehouse: this.warehouse,
			up_to: this.fields.up_to.get_value(),
			customer: this.fields.customer.get_value(),
		});
		const names = new Set((this.orders || []).map((o) => o.name));
		[...this.selected].forEach((n) => !names.has(n) && this.selected.delete(n));
		this.render_orders();
	}

	render_orders() {
		const rows = (this.orders || [])
			.map((o) => {
				const overdue = o.delivery_date && o.delivery_date < frappe.datetime.get_today();
				return `<tr>
					<td><input type="checkbox" class="wf-order" data-name="${ware_flow.e(o.name)}" ${this.selected.has(o.name) ? "checked" : ""}></td>
					<td>${ware_flow.link("Sales Order", o.name)}</td>
					<td>${ware_flow.e(o.customer_name || o.customer)}</td>
					<td class="${overdue ? "text-danger" : ""}">${o.delivery_date ? frappe.datetime.str_to_user(o.delivery_date) : ""}</td>
					<td class="text-right">${o.lines}</td>
					<td class="text-right">${ware_flow.qty(o.qty)}</td>
					<td>${ware_flow.pill(o.readiness)}</td>
				</tr>`;
			})
			.join("");
		this.$root.find(".wf-planner__table").html(
			rows
				? `<table class="table table-condensed table-hover"><thead><tr><th></th><th>${__("Order")}</th><th>${__("Customer")}</th>
					<th>${__("Due")}</th><th class="text-right">${__("Lines")}</th><th class="text-right">${__("Qty")}</th><th>${__("Stock")}</th></tr></thead>
					<tbody>${rows}</tbody></table>`
				: `<div class="wf-empty">${__("No orders are waiting to be picked from this warehouse.")}</div>`
		);
		this.update_count();
	}

	update_count() {
		this.$root.find(".wf-planner__count").text(this.selected.size ? __("{0} order(s) selected", [this.selected.size]) : "");
	}

	async create(release) {
		if (!this.selected.size) return frappe.msgprint(__("Select the orders for the wave."));
		const v = this.form.get_values();
		const r = await ware_flow.call(
			"create_wave",
			Object.assign({ warehouse: this.warehouse, orders: [...this.selected], release: release ? 1 : 0 }, v),
			{ freeze: true, freeze_message: release ? __("Allocating stock and planning the route...") : __("Creating the wave...") }
		);
		if (!r) return;
		this.selected.clear();
		if (release) {
			frappe.msgprint({
				title: __("Wave {0} released", [r.wave]),
				indicator: r.short_orders && r.short_orders.length ? "orange" : "green",
				message: `${__("{0} picks, {1} m walk ({2}% shorter than order by order).", [r.lines, ware_flow.qty(r.distance), ware_flow.qty(r.saved)])}
					${r.short_orders && r.short_orders.length ? "<br>" + __("Not enough stock for: {0}", [r.short_orders.map(ware_flow.e).join(", ")]) : ""}`,
			});
		} else {
			frappe.show_alert({ message: __("Wave {0} created", [r.wave]), indicator: "green" });
		}
		this.refresh();
	}

	on_create() {
		this.create(false);
	}

	on_release_new() {
		this.create(true);
	}

	async load_waves() {
		if (!this.warehouse) {
			this.$root.find(".wf-planner__wave-list").empty();
			return;
		}
		const waves = (await ware_flow.call("active_waves", { warehouse: this.warehouse })) || [];
		this.$root.find(".wf-planner__wave-list").html(
			waves
				.map(
					(w) => `<div class="wf-wave">
						<div class="wf-wave__head">${ware_flow.link("WMS Pick Wave", w.name)} ${ware_flow.pill(w.status)} ${w.priority !== "Normal" ? ware_flow.pill(w.priority) : ""}
							<span class="text-muted">${w.assigned_to ? ware_flow.e(w.assigned_to) : __("anyone")}</span></div>
						<div class="wf-progress"><span style="width:${flt(w.progress)}%"></span></div>
						<div class="wf-muted">${__("{0} of {1} picks", [w.picked_lines || 0, w.total_lines || 0])}
							${w.short_lines ? " · " + __("{0} short", [w.short_lines]) : ""}
							${w.route_distance ? " · " + ware_flow.qty(w.route_distance) + " m" : ""}
							${w.distance_saved ? " · " + __("{0}% shorter", [ware_flow.qty(w.distance_saved)]) : ""}
							${w.estimated_minutes ? " · ~" + Math.round(w.estimated_minutes) + " " + __("min") : ""}</div>
						<div class="wf-actions">
							${w.status === "Draft" ? `<button type="button" class="btn btn-xs btn-primary" data-action="release" data-value="${ware_flow.e(w.name)}">${__("Release")}</button>` : ""}
							${w.status !== "Draft" ? `<a class="btn btn-xs btn-default" target="_blank" rel="noopener" href="${ware_flow.print_url("WMS Pick Wave", w.name, "WMS Pick List")}">${__("Pick list")}</a>
								<button type="button" class="btn btn-xs btn-default" data-action="route" data-value="${ware_flow.e(w.name)}">${__("Route")}</button>` : ""}
							<button type="button" class="btn btn-xs btn-default" data-action="cancel" data-value="${ware_flow.e(w.name)}">${__("Cancel")}</button>
						</div>
					</div>`
				)
				.join("") || `<div class="wf-empty">${__("No open waves.")}</div>`
		);
	}

	async on_release(name) {
		const r = await ware_flow.call("release_wave", { wave: name }, { freeze: true, freeze_message: __("Allocating stock and planning the route...") });
		if (r) frappe.show_alert({ message: __("{0} released: {1} picks, {2} m", [name, r.lines, ware_flow.qty(r.distance)]), indicator: "green" });
		this.refresh();
	}

	on_route(name) {
		frappe.route_options = { wave: name };
		frappe.set_route("wms-warehouse-map");
	}

	on_cancel(name) {
		frappe.confirm(__("Cancel wave {0}? Its reserved stock is released; goods already picked stay at the packing area.", [name]), async () => {
			await ware_flow.call("cancel_wave", { wave: name });
			this.refresh();
		});
	}
};
