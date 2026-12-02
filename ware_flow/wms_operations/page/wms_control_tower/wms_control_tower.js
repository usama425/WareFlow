// Control Tower: today's work in one warehouse: open tasks, waves in progress, orders waiting to be packed,
// counts, exceptions, the dock schedule and how many picks each operator has done. It updates itself.
frappe.pages["wms-control-tower"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Control Tower"), single_column: true });
	wrapper.control_tower = new ware_flow.ControlTower(page);
};

frappe.pages["wms-control-tower"].on_page_show = function (wrapper) {
	wrapper.control_tower && wrapper.control_tower.show();
};

frappe.pages["wms-control-tower"].on_page_hide = function (wrapper) {
	wrapper.control_tower && wrapper.control_tower.hide();
};

frappe.provide("ware_flow");

ware_flow.ControlTower = class ControlTower {
	constructor(page) {
		this.page = page;
		this.warehouse_field = page.add_field({
			fieldname: "warehouse",
			label: __("Warehouse"),
			fieldtype: "Link",
			options: "WMS Warehouse",
			change: () => {
				const value = this.warehouse_field.get_value();
				if (value === this.warehouse) return;
				this.warehouse = value;
				ware_flow.remember_warehouse(value);
				this.refresh();
			},
		});
		page.set_primary_action(__("Refresh"), () => this.refresh(), "refresh");
		page.add_inner_button(__("Wave Planner"), () => frappe.set_route("wms-wave-planner"));
		page.add_inner_button(__("Warehouse Map"), () => frappe.set_route("wms-warehouse-map"));
		page.add_inner_button(__("Replenish now"), () => this.replenish());
		this.$root = $(`<div class="wf-tower">
			<div class="wf-tower__kpis"></div>
			<div class="wf-tower__grid">
				<div class="wf-card"><h5>${__("Waves")}</h5><div class="wf-tower__waves"></div></div>
				<div class="wf-card"><h5>${__("Oldest putaways")}</h5><div class="wf-tower__putaways"></div></div>
				<div class="wf-card"><h5>${__("Dock today")}</h5><div class="wf-tower__dock"></div></div>
				<div class="wf-card"><h5>${__("Exceptions")}</h5><div class="wf-tower__exceptions"></div></div>
				<div class="wf-card"><h5>${__("Pickers today")}</h5><div class="wf-tower__operators"></div></div>
			</div>
			<div class="wf-tower__updated text-muted"></div>
		</div>`).appendTo(page.main);
		this.$root.on("click", "[data-dock]", (e) => {
			const $el = $(e.currentTarget);
			this.dock_status($el.attr("data-dock"), $el.attr("data-status"));
		});
	}

	show() {
		if (!this.warehouse && ware_flow.default_warehouse()) this.warehouse_field.set_value(ware_flow.default_warehouse());
		this.refresh();
		this.stop_watch = ware_flow.watch(() => this.refresh(), () => this.warehouse);
		this.timer = setInterval(() => this.refresh(), 60 * 1000);
	}

	hide() {
		this.stop_watch && this.stop_watch();
		clearInterval(this.timer);
	}

	async refresh() {
		if (!this.warehouse) {
			this.$root.find(".wf-tower__kpis").html(`<div class="wf-empty">${__("Choose a warehouse.")}</div>`);
			return;
		}
		const d = await ware_flow.call("control_tower", { warehouse: this.warehouse });
		if (!d) return;
		this.render(d);
	}

	kpi(label, value, route, color) {
		return `<a class="wf-kpi ${value && color ? color : ""}" href="${route}"><span class="wf-kpi__value">${cint(value)}</span><span class="wf-kpi__label">${label}</span></a>`;
	}

	render(d) {
		const k = d.kpis;
		const wh = encodeURIComponent(this.warehouse);
		this.$root.find(".wf-tower__kpis").html(
			[
				this.kpi(__("Putaways open"), k.putaways, `/desk/wms-putaway-task?status=Open&warehouse=${wh}`, "orange"),
				this.kpi(__("Moves open"), k.moves, `/desk/wms-move-task?status=Open&warehouse=${wh}`, "blue"),
				this.kpi(__("Waves picking"), k.waves, `/desk/wms-pick-wave?warehouse=${wh}`, "blue"),
				this.kpi(__("Orders to pack"), k.to_pack, "/desk/wms-pack-station", "purple"),
				this.kpi(__("Counts open"), k.counts, `/desk/wms-cycle-count?warehouse=${wh}`, "yellow"),
				this.kpi(__("Exceptions"), k.exceptions, `/desk/wms-exception?status=Open&warehouse=${wh}`, "red"),
				this.kpi(__("Shipped today"), k.shipped_today, `/desk/wms-packing?warehouse=${wh}`, "green"),
			].join("")
		);
		this.$root.find(".wf-tower__waves").html(
			(d.waves || [])
				.map(
					(w) => `<div class="wf-wave">
						<div class="wf-wave__head">${ware_flow.link("WMS Pick Wave", w.name)} ${ware_flow.pill(w.status)}
							<span class="text-muted">${ware_flow.e(w.assigned_to || "")}</span></div>
						<div class="wf-progress"><span style="width:${flt(w.progress)}%"></span></div>
						<div class="wf-muted">${__("{0} of {1} picks", [w.picked_lines || 0, w.total_lines || 0])}${w.short_lines ? " · " + __("{0} short", [w.short_lines]) : ""}</div>
					</div>`
				)
				.join("") || `<div class="wf-empty">${__("No waves open.")}</div>`
		);
		this.$root.find(".wf-tower__putaways").html(
			(d.oldest_putaways || []).length
				? `<table class="table table-condensed"><tbody>${d.oldest_putaways
						.map(
							(t) => `<tr><td>${ware_flow.link("WMS Putaway Task", t.name)}<br><small>${ware_flow.e(t.item_code)} × ${ware_flow.qty(t.qty)}</small></td>
							<td>${ware_flow.e(t.from_location)} → ${ware_flow.e(t.suggested_location || "?")}</td>
							<td class="text-right text-muted">${frappe.datetime.comment_when(t.creation, true)}</td></tr>`
						)
						.join("")}</tbody></table>`
				: `<div class="wf-empty">${__("Everything is put away.")}</div>`
		);
		const next = { Scheduled: ["Arrived", "No Show"], Arrived: ["In Progress", "Completed"], "In Progress": ["Completed"] };
		this.$root.find(".wf-tower__dock").html(
			(d.dock || [])
				.map(
					(a) => `<div class="wf-dock">
						<div><b>${frappe.datetime.str_to_user(a.scheduled_start).split(" ").pop()}</b> ${ware_flow.pill(__(a.direction), a.direction === "Inbound" ? "blue" : "purple")}
							${ware_flow.link("WMS Dock Appointment", a.name, a.party_name || a.carrier || a.vehicle_no || a.name)} ${ware_flow.pill(a.status)}</div>
						<div class="wf-muted">${ware_flow.e(a.dock_door || "")}${a.vehicle_no ? " · " + ware_flow.e(a.vehicle_no) : ""}</div>
						<div class="wf-actions">${(next[a.status] || [])
							.map((s) => `<button type="button" class="btn btn-xs btn-default" data-dock="${ware_flow.e(a.name)}" data-status="${ware_flow.e(s)}">${__(s)}</button>`)
							.join("")}</div>
					</div>`
				)
				.join("") || `<div class="wf-empty">${__("No appointments today.")}</div>`
		);
		this.$root.find(".wf-tower__exceptions").html(
			(d.exceptions || [])
				.map(
					(x) => `<div class="wf-row-static">${ware_flow.link("WMS Exception", x.name, __(x.exception_type))}
						<span class="text-muted">${ware_flow.e(x.location || "")} ${ware_flow.e(x.item_code || "")}${flt(x.qty) ? " × " + ware_flow.qty(x.qty) : ""}</span>
						<span class="text-muted pull-right">${frappe.datetime.comment_when(x.reported_on, true)}</span></div>`
				)
				.join("") || `<div class="wf-empty">${__("No open exceptions.")}</div>`
		);
		this.$root.find(".wf-tower__operators").html(
			(d.operators || []).length
				? `<table class="table table-condensed"><thead><tr><th>${__("Picker")}</th><th class="text-right">${__("Picks")}</th><th class="text-right">${__("Units")}</th><th class="text-right">${__("Picks / hour")}</th></tr></thead>
					<tbody>${d.operators
						.map(
							(o) => `<tr><td>${ware_flow.e(o.full_name || o.user)}</td><td class="text-right">${cint(o.lines)}</td>
							<td class="text-right">${ware_flow.qty(o.units)}</td><td class="text-right">${o.per_hour == null ? "" : ware_flow.qty(o.per_hour)}</td></tr>`
						)
						.join("")}</tbody></table>`
				: `<div class="wf-empty">${__("No picks yet today.")}</div>`
		);
		this.$root.find(".wf-tower__updated").text(__("Updated {0}", [frappe.datetime.str_to_user(frappe.datetime.now_datetime())]));
	}

	async dock_status(name, status) {
		await ware_flow.call("dock_status", { appointment: name, status });
		this.refresh();
	}

	async replenish() {
		if (!this.warehouse) return;
		const n = await ware_flow.call("replenish_now", { warehouse: this.warehouse });
		frappe.show_alert({ message: n ? __("{0} replenishment task(s) created", [n]) : __("Every pick face is stocked"), indicator: "green" });
		this.refresh();
	}
};
