// Warehouse Map: the floor plan drawn from the locations' coordinates, coloured by how full the locations are,
// their zone, their velocity class or the soonest expiry. A wave's walking route can be drawn on top.
frappe.pages["wms-warehouse-map"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Warehouse Map"), single_column: true });
	wrapper.warehouse_map = new ware_flow.WarehouseMap(page);
};

frappe.pages["wms-warehouse-map"].on_page_show = function (wrapper) {
	wrapper.warehouse_map && wrapper.warehouse_map.show();
};

frappe.pages["wms-warehouse-map"].on_page_hide = function (wrapper) {
	wrapper.warehouse_map && wrapper.warehouse_map.hide();
};

frappe.provide("ware_flow");

ware_flow.MAP_MODES = {
	Fill: [
		[__("Empty"), "#f1f3f5"],
		[__("Up to 50%"), "#b2f2bb"],
		[__("50-80%"), "#ffe066"],
		[__("80-95%"), "#ffa94d"],
		[__("Full"), "#ff6b6b"],
	],
	Velocity: [
		["A", "#2f9e44"],
		["B", "#1c7ed6"],
		["C", "#adb5bd"],
		[__("No picks"), "#f1f3f5"],
	],
	Expiry: [
		[__("Expired"), "#e03131"],
		[__("Within 30 days"), "#fd7e14"],
		[__("Within 90 days"), "#fcc419"],
		[__("Later"), "#69db7c"],
		[__("No expiry"), "#f1f3f5"],
	],
};

ware_flow.WarehouseMap = class WarehouseMap {
	constructor(page) {
		this.page = page;
		this.scale = 26; // pixels per metre
		this.mode = "Fill";
		this.fields = {
			warehouse: page.add_field({
				fieldname: "warehouse",
				label: __("Warehouse"),
				fieldtype: "Link",
				options: "WMS Warehouse",
				change: () => this.on_warehouse(),
			}),
			mode: page.add_field({
				fieldname: "mode",
				label: __("Colour by"),
				fieldtype: "Select",
				options: ["Fill", "Zone", "Velocity", "Expiry"].join("\n"),
				default: "Fill",
				change: () => {
					this.mode = this.fields.mode.get_value() || "Fill";
					this.draw();
				},
			}),
			wave: page.add_field({
				fieldname: "wave",
				label: __("Show route of wave"),
				fieldtype: "Link",
				options: "WMS Pick Wave",
				get_query: () => ({ filters: { warehouse: this.warehouse, status: ["not in", ["Draft", "Cancelled"]] } }),
				change: () => this.load_route(),
			}),
		};
		page.set_primary_action(__("Refresh"), () => this.load(), "refresh");
		page.add_inner_button(__("Zoom in"), () => this.zoom(1.25));
		page.add_inner_button(__("Zoom out"), () => this.zoom(0.8));
		this.$root = $(`
			<div class="wf-map">
				<div class="wf-map__canvas wf-card"><div class="wf-map__areas"></div><div class="wf-map__svg"></div><div class="wf-map__legend"></div></div>
				<div class="wf-map__panel wf-card"><div class="wf-empty">${__("Click a rack to see what is in it.")}</div></div>
			</div>`).appendTo(page.main);
		this.$svg = this.$root.find(".wf-map__svg");
		this.$panel = this.$root.find(".wf-map__panel");
		this.$root.on("click", "[data-cell]", (e) => this.show_cell($(e.currentTarget).attr("data-cell")));
		this.$root.on("click", "[data-location]", (e) => this.show_location($(e.currentTarget).attr("data-location")));
	}

	show() {
		const options = frappe.route_options || {};
		frappe.route_options = null;
		if (options.warehouse) this.fields.warehouse.set_value(options.warehouse);
		else if (!this.warehouse && ware_flow.default_warehouse()) this.fields.warehouse.set_value(ware_flow.default_warehouse());
		if (options.wave) {
			frappe.db.get_value("WMS Pick Wave", options.wave, "warehouse").then((r) => {
				const wh = r && r.message && r.message.warehouse;
				if (wh && wh !== this.warehouse) this.fields.warehouse.set_value(wh);
				this.fields.wave.set_value(options.wave);
			});
		}
		if (this.warehouse) this.load();
		this.stop_watch = ware_flow.watch(() => this.load(), () => this.warehouse);
	}

	hide() {
		this.stop_watch && this.stop_watch();
	}

	on_warehouse() {
		const value = this.fields.warehouse.get_value();
		if (value === this.warehouse) return;
		this.warehouse = value;
		ware_flow.remember_warehouse(value);
		this.route = null;
		this.load();
	}

	zoom(factor) {
		this.scale = Math.max(8, Math.min(80, this.scale * factor));
		this.draw();
	}

	async load() {
		if (!this.warehouse) return;
		this.data = await ware_flow.call("warehouse_map", { warehouse: this.warehouse });
		this.cells = {};
		this.areas = [];
		(this.data.locations || []).forEach((l) => {
			if (!l.aisle) {
				this.areas.push(l);
				return;
			}
			const key = `${flt(l.x, 2)}|${flt(l.y, 2)}`;
			(this.cells[key] = this.cells[key] || { key, x: flt(l.x), y: flt(l.y), aisle: l.aisle, bay: l.bay, locations: [] }).locations.push(l);
		});
		this.draw();
		if (this.fields.wave.get_value()) this.load_route();
	}

	async load_route() {
		const wave = this.fields.wave.get_value();
		this.route = wave ? await ware_flow.call("wave_route", { wave }) : null;
		this.draw();
	}

	color(cell) {
		const ls = cell.locations;
		if (this.mode === "Zone") {
			return (ls.find((l) => l.zone_color) || {}).zone_color || "#e9ecef";
		}
		if (this.mode === "Velocity") {
			const classes = ls.map((l) => l.velocity_class).filter(Boolean).sort();
			return { A: "#2f9e44", B: "#1c7ed6", C: "#adb5bd" }[classes[0]] || "#f1f3f5";
		}
		if (this.mode === "Expiry") {
			const dates = ls.map((l) => l.soonest_expiry).filter(Boolean).sort();
			if (!dates.length) return "#f1f3f5";
			const days = frappe.datetime.get_day_diff(dates[0], this.data.today);
			return days < 0 ? "#e03131" : days <= 30 ? "#fd7e14" : days <= 90 ? "#fcc419" : "#69db7c";
		}
		const fill = Math.max(...ls.map((l) => flt(l.fill_percent)));
		const qty = ls.reduce((a, l) => a + flt(l.qty_on_hand), 0);
		if (!qty) return "#f1f3f5";
		return fill < 50 ? "#b2f2bb" : fill < 80 ? "#ffe066" : fill < 95 ? "#ffa94d" : "#ff6b6b";
	}

	// the walking path between two points: along an aisle, or out to a cross aisle, across and back in
	path(a, b) {
		const L = flt(this.data.aisle_length) || 30;
		if (Math.abs(a[0] - b[0]) < 0.05 && a[1] >= 0 && b[1] >= 0) return [a, b];
		const front = Math.abs(a[1]) + Math.abs(b[1]);
		const back = a[1] >= 0 && b[1] >= 0 ? L - a[1] + (L - b[1]) : Infinity;
		const y = back < front ? L : 0;
		return [a, [a[0], y], [b[0], y], b];
	}

	draw() {
		if (!this.data) return;
		const s = this.scale;
		const cells = Object.values(this.cells);
		const xs = cells.map((c) => c.x).concat([this.data.dock[0]]);
		const ys = cells.map((c) => c.y).concat([this.data.dock[1], 0, flt(this.data.aisle_length) || 0]);
		const min_x = Math.min(...xs) - 2;
		const max_x = Math.max(...xs) + 2;
		const min_y = Math.min(...ys) - 1.5;
		const max_y = Math.max(...ys) + 1.5;
		const X = (x) => (x - min_x) * s;
		const Y = (y) => (y - min_y) * s;
		const w = (max_x - min_x) * s;
		const h = (max_y - min_y) * s;
		const rack_w = 1.4 * s;
		const rack_h = Math.max(0.9 * s, 8);
		const aisles = {};
		cells.forEach((c) => (aisles[c.aisle] = c.x));
		let svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${__("Warehouse map")}">`;
		svg += `<line x1="0" y1="${Y(0)}" x2="${w}" y2="${Y(0)}" class="wf-map__cross"/>`;
		if (this.data.aisle_length) svg += `<line x1="0" y1="${Y(this.data.aisle_length)}" x2="${w}" y2="${Y(this.data.aisle_length)}" class="wf-map__cross"/>`;
		Object.entries(aisles).forEach(([aisle, x]) => {
			svg += `<text x="${X(x)}" y="${Y(0) - 6}" text-anchor="middle" class="wf-map__aisle">${ware_flow.e(aisle)}</text>`;
		});
		cells.forEach((c) => {
			const blocked = c.locations.some((l) => l.status === "Blocked");
			const counting = c.locations.some((l) => l.status === "Counting");
			const title = `${c.locations.map((l) => l.name).join(", ")} · ${__("{0} units", [ware_flow.qty(c.locations.reduce((a, l) => a + flt(l.qty_on_hand), 0))])}`;
			svg += `<g data-cell="${ware_flow.e(c.key)}" class="wf-map__cell ${blocked ? "blocked" : ""} ${counting ? "counting" : ""} ${this.selected === c.key ? "selected" : ""}">
				<title>${ware_flow.e(title)}</title>
				<rect x="${X(c.x) - rack_w / 2}" y="${Y(c.y) - rack_h / 2}" width="${rack_w}" height="${rack_h}" rx="2" fill="${this.color(c)}"/>
				${s >= 22 ? `<text x="${X(c.x)}" y="${Y(c.y) + 4}" text-anchor="middle" class="wf-map__label">${c.bay}</text>` : ""}
			</g>`;
		});
		svg += `<g class="wf-map__dock"><rect x="${X(this.data.dock[0]) - 18}" y="${Y(this.data.dock[1]) - 9}" width="36" height="18" rx="3"/>
			<text x="${X(this.data.dock[0])}" y="${Y(this.data.dock[1]) + 4}" text-anchor="middle">${__("Dock")}</text></g>`;
		const route = this.route && this.route.route;
		if (route && route.stops) {
			const points = [route.start, ...route.stops.map((st) => [st[1], st[2]]), route.end || route.start];
			let walk = [];
			for (let i = 0; i + 1 < points.length; i++) {
				const leg = this.path(points[i], points[i + 1]);
				walk = walk.concat(i ? leg.slice(1) : leg);
			}
			svg += `<polyline class="wf-map__route" points="${walk.map((p) => `${X(p[0])},${Y(p[1])}`).join(" ")}"/>`;
			route.stops.forEach((st, i) => {
				svg += `<g class="wf-map__stop"><circle cx="${X(st[1])}" cy="${Y(st[2])}" r="9"/><text x="${X(st[1])}" y="${Y(st[2]) + 4}" text-anchor="middle">${i + 1}</text></g>`;
			});
		}
		svg += "</svg>";
		this.$svg.html(svg);
		this.$root.find(".wf-map__areas").html(
			this.areas
				.map((a) => `<button type="button" class="btn btn-xs btn-default" data-location="${ware_flow.e(a.name)}">${ware_flow.e(a.name)} · ${ware_flow.e(__(a.location_type))}
					${flt(a.qty_on_hand) ? `<span class="badge">${ware_flow.qty(a.qty_on_hand)}</span>` : ""}</button>`)
				.join("")
		);
		const legend = this.mode === "Zone"
			? (this.data.zones || []).map((z) => [z.zone_name || z.name, z.color || "#e9ecef"])
			: ware_flow.MAP_MODES[this.mode];
		const r = this.route;
		this.$root.find(".wf-map__legend").html(
			legend.map(([label, color]) => `<span><i style="background:${ware_flow.e(color)}"></i>${ware_flow.e(label)}</span>`).join("") +
				`<span><i class="blocked"></i>${__("Blocked")}</span><span><i class="counting"></i>${__("Being counted")}</span>` +
				(r && r.route ? `<span class="wf-map__route-info">${__("Route: {0} m with {1}, {2}% shorter than order by order", [ware_flow.qty(r.distance), ware_flow.e(r.method || ""), ware_flow.qty(r.saved)])}</span>` : "")
		);
	}

	show_cell(key) {
		const cell = this.cells[key];
		if (!cell) return;
		this.selected = key;
		this.draw();
		const rows = cell.locations
			.slice()
			.sort((a, b) => cint(b.level) - cint(a.level))
			.map(
				(l) => `<tr data-location="${ware_flow.e(l.name)}" class="wf-clickable">
					<td><b>${ware_flow.e(l.name)}</b><br><small>${ware_flow.e(__(l.location_type))}${l.velocity_class ? " · " + l.velocity_class : ""}</small></td>
					<td class="text-right">${ware_flow.qty(l.qty_on_hand)}<br><small>${cint(l.item_count)} ${__("items")}</small></td>
					<td class="text-right">${ware_flow.qty(l.fill_percent)}%<br>${l.status !== "Active" ? ware_flow.pill(l.status) : ""}</td>
				</tr>`
			)
			.join("");
		this.$panel.html(`<h5>${__("Aisle {0}, bay {1}", [ware_flow.e(cell.aisle), cell.bay])}</h5>
			<table class="table table-condensed"><thead><tr><th>${__("Level")}</th><th class="text-right">${__("Units")}</th><th class="text-right">${__("Full")}</th></tr></thead><tbody>${rows}</tbody></table>
			<div class="wf-map__detail"></div>`);
	}

	async show_location(name) {
		const r = await ware_flow.call("location_detail", { location: name });
		const loc = r.location;
		const $target = this.$panel.find(".wf-map__detail").length ? this.$panel.find(".wf-map__detail") : this.$panel;
		$target.html(`<h5>${ware_flow.link("WMS Location", loc.name)} ${ware_flow.pill(loc.status)}</h5>
			<div class="wf-muted">${ware_flow.e(__(loc.location_type))}${loc.zone ? " · " + ware_flow.e(loc.zone) : ""} · ${ware_flow.qty(loc.fill_percent)}% ${__("full")}</div>
			${(r.contents || []).length ? `<table class="table table-condensed"><tbody>${r.contents
				.map((c) => `<tr><td><b>${ware_flow.e(c.item_code)}</b><br><small>${ware_flow.e(c.item_name || "")}${c.batch_no ? " · " + ware_flow.e(c.batch_no) : ""}${c.expiry_date ? " · " + frappe.datetime.str_to_user(c.expiry_date) : ""}</small></td>
					<td class="text-right">${ware_flow.qty(c.qty)}${flt(c.reserved_qty) ? `<br><small>${__("{0} reserved", [ware_flow.qty(c.reserved_qty)])}</small>` : ""}</td></tr>`)
				.join("")}</tbody></table>` : `<div class="wf-empty">${__("Empty")}</div>`}
			${(r.movements || []).length ? `<div class="wf-label">${__("Last movements")}</div><ul class="wf-plain wf-small">${r.movements
				.map((m) => `<li>${frappe.datetime.str_to_user(m.posting_datetime)} · ${ware_flow.e(__(m.movement))} ${ware_flow.e(m.item_code)}
					<b class="${flt(m.qty_change) < 0 ? "text-danger" : "text-success"}">${flt(m.qty_change) > 0 ? "+" : ""}${ware_flow.qty(m.qty_change)}</b></li>`)
				.join("")}</ul>` : ""}`);
	}
};
