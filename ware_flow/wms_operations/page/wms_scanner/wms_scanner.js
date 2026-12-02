// WareFlow Scanner: the handheld screen for putaway, picking, moves, counting and lookups. Works with a
// keyboard-wedge barcode scanner (it types the code and Enter), the phone camera, or typing.
frappe.pages["wms-scanner"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("WareFlow Scanner"), single_column: true });
	wrapper.wms_scanner = new ware_flow.ScannerApp(page);
};

frappe.pages["wms-scanner"].on_page_show = function (wrapper) {
	wrapper.wms_scanner && wrapper.wms_scanner.show();
};

frappe.pages["wms-scanner"].on_page_hide = function (wrapper) {
	wrapper.wms_scanner && wrapper.wms_scanner.hide();
};

frappe.provide("ware_flow");

ware_flow.SCAN_MODES = ["Putaway", "Pick", "Move", "Count", "Lookup"];

ware_flow.ScannerApp = class ScannerApp {
	constructor(page) {
		this.page = page;
		this.mode = localStorage.getItem("ware_flow_mode") || "Putaway";
		this.state = {};
		this.config = {};
		this.$root = $(`
			<div class="wf-scanner">
				<div class="wf-scanner__top">
					<select class="form-control input-sm wf-warehouse" aria-label="${__("Warehouse")}"></select>
					<div class="wf-modes">${ware_flow.SCAN_MODES.map(
						(m) => `<button type="button" class="btn btn-sm btn-default" data-mode="${m}">${__(m)}</button>`
					).join("")}</div>
				</div>
				<form class="wf-scanbox" autocomplete="off">
					<input class="form-control wf-scan-input" autocapitalize="characters" spellcheck="false"
						placeholder="${__("Scan or type a barcode")}" aria-label="${__("Barcode")}">
					<button type="submit" class="btn btn-primary">${__("Go")}</button>
					<button type="button" class="btn btn-default wf-camera">${__("Camera")}</button>
				</form>
				<div class="wf-msg" role="status" aria-live="polite"></div>
				<div class="wf-view"></div>
			</div>`).appendTo(page.main);
		this.$input = this.$root.find(".wf-scan-input");
		this.$view = this.$root.find(".wf-view");
		this.$msg = this.$root.find(".wf-msg");
		this.$warehouse = this.$root.find(".wf-warehouse");

		page.set_secondary_action(__("Report a Problem"), () => this.report_problem());
		page.add_menu_item(__("Sound on / off"), () => {
			ware_flow.muted = !ware_flow.muted;
			frappe.show_alert(ware_flow.muted ? __("Sound off") : __("Sound on"));
		});

		this.$root.find(".wf-scanbox").on("submit", (e) => {
			e.preventDefault();
			const raw = (this.$input.val() || "").trim();
			const source = this._first_key && Date.now() - this._first_key < 300 ? "Scanner" : "Keyboard";
			this._first_key = null;
			this.$input.val("");
			if (raw) this.on_scan(raw, source);
		});
		this.$input.on("keydown", (e) => {
			if (e.key !== "Enter" && !this._first_key) this._first_key = Date.now();
		});
		this.$root.find(".wf-camera").on("click", () => ware_flow.camera_scan((raw) => this.on_scan(raw, "Camera")));
		this.$root.on("click", "[data-mode]", (e) => this.set_mode($(e.currentTarget).attr("data-mode")));
		this.$warehouse.on("change", () => {
			this.warehouse = this.$warehouse.val();
			ware_flow.remember_warehouse(this.warehouse);
			this.reset();
		});
		this.$view.on("click", "[data-action]", (e) => {
			const $el = $(e.currentTarget);
			const fn = this[`on_${$el.attr("data-action")}`];
			if (fn) fn.call(this, $el.attr("data-value"), $el);
		});
		// a click anywhere that isn't a field puts the cursor back in the scan box
		this.$root.on("click", (e) => {
			if (!$(e.target).closest("input, select, textarea, button, a").length) this.focus();
		});
	}

	async show() {
		if (!this.loaded) {
			this.config = (await ware_flow.call("boot")) || {};
			ware_flow.muted = !this.config.scan_sound;
			const remembered = ware_flow.default_warehouse();
			const names = this.config.warehouses || [];
			this.$warehouse.html(names.map((w) => `<option value="${ware_flow.e(w)}">${ware_flow.e(w)}</option>`).join(""));
			this.warehouse = names.includes(remembered) ? remembered : this.config.warehouse || names[0];
			this.$warehouse.val(this.warehouse);
			this.loaded = true;
			if (!names.length) {
				this.$view.html(`<div class="wf-empty">${__("No WMS warehouse is set up for you yet. Ask a WMS manager to add you as an operator.")}</div>`);
				return;
			}
		}
		this.set_mode(this.mode);
		this.stop_watch = ware_flow.watch(() => this.refresh_lists(), () => this.warehouse);
	}

	hide() {
		this.stop_watch && this.stop_watch();
	}

	focus() {
		if ($(".modal.show").length) return;
		setTimeout(() => {
			if (!this.$view.find("input:focus, select:focus, textarea:focus").length) this.$input.trigger("focus");
		}, 60);
	}

	say(message, ok = true) {
		this.$msg
			.removeClass("ok error")
			.addClass(ok ? "ok" : "error")
			.html(ware_flow.e(message))
			.show();
		ware_flow.beep(ok);
	}

	set_mode(mode) {
		this.mode = mode;
		localStorage.setItem("ware_flow_mode", mode);
		this.$root.find("[data-mode]").each((_, el) => {
			$(el).toggleClass("btn-primary", el.dataset.mode === mode).toggleClass("btn-default", el.dataset.mode !== mode);
		});
		this.reset();
	}

	reset() {
		this.state = {};
		this.$msg.hide();
		this.load();
	}

	// the operator is in a list (not in the middle of a task): reload it when something changes
	refresh_lists() {
		const s = this.state;
		if ((this.mode === "Putaway" && !s.task) || (this.mode === "Pick" && !s.wave) || (this.mode === "Move" && !s.task) || (this.mode === "Count" && !s.count)) {
			this.load();
		}
	}

	async load() {
		if (!this.warehouse) return;
		const loaders = {
			Putaway: () => ware_flow.call("putaway_queue", { warehouse: this.warehouse }).then((r) => (this.state.tasks = r || [])),
			Pick: () => ware_flow.call("my_waves", { warehouse: this.warehouse }).then((r) => (this.state.waves = r || [])),
			Move: () => ware_flow.call("move_queue", { warehouse: this.warehouse }).then((r) => (this.state.tasks = r || [])),
			Count: () => ware_flow.call("count_queue", { warehouse: this.warehouse }).then((r) => (this.state.counts = r || [])),
			Lookup: () => Promise.resolve(),
		};
		await loaders[this.mode]();
		this.render();
	}

	render() {
		const fn = this[`render_${this.mode.toLowerCase()}`];
		this.$view.html(fn.call(this) || "");
		this.focus();
	}

	prompt(text) {
		return `<div class="wf-prompt">${ware_flow.e(text)}</div>`;
	}

	// a server call from the handheld: {ok: false, message} comes back instead of an error dialog
	async act(method, args) {
		let r;
		try {
			r = await ware_flow.call(method, Object.assign({ source: this.source }, args), { freeze: false });
		} catch (e) {
			r = null;
		}
		if (!r) {
			this.say(__("No answer from the server: try again."), false);
			return null;
		}
		if (r.ok === false) {
			this.say(r.message, false);
			return null;
		}
		return r;
	}

	on_scan(raw, source) {
		this.source = source;
		const handler = this[`scan_${this.mode.toLowerCase()}`];
		handler.call(this, raw);
	}

	// ------------------------------------------------------------ putaway
	render_putaway() {
		const s = this.state;
		if (!s.task) {
			if (!(s.tasks || []).length) return `<div class="wf-empty">${__("Nothing to put away. Well done!")}</div>`;
			return `${this.prompt(__("Pick a task, or scan the item you are holding"))}
				<div class="wf-list">${s.tasks
					.map(
						(t) => `<button type="button" class="wf-row" data-action="open_putaway" data-value="${ware_flow.e(t.name)}">
						<span class="wf-row__main"><b>${ware_flow.e(t.item_code)}</b> × ${ware_flow.qty(t.qty)} ${ware_flow.e(t.stock_uom || "")}
							<small>${ware_flow.e(t.item_name || "")}${t.batch_no ? " · " + __("Batch") + " " + ware_flow.e(t.batch_no) : ""}</small></span>
						<span class="wf-row__side">${t.suggested_location ? "→ " + ware_flow.e(t.suggested_location) : __("choose")}
							${t.priority !== "Normal" ? ware_flow.pill(t.priority) : ""}</span>
					</button>`
					)
					.join("")}</div>`;
		}
		const t = s.task;
		const need_item = this.config.require_item_scan && !s.item_raw;
		const step = need_item ? __("Scan the item to confirm you have the right goods") : __("Scan the location you put it in");
		const reasons = (this.config.overrides || []).map((r) => `<option value="${ware_flow.e(r)}">${ware_flow.e(__(r))}</option>`).join("");
		return `<div class="wf-card">
			<div class="wf-label">${__("Item")}</div>
			<div class="wf-big">${ware_flow.e(t.item_code)}</div>
			<div class="wf-muted">${ware_flow.e(t.item_name || "")}${t.batch_no ? " · " + __("Batch") + " " + ware_flow.e(t.batch_no) : ""}</div>
			<div class="wf-grid">
				<div><div class="wf-label">${__("From")}</div>${ware_flow.e(t.from_location)}</div>
				<div><div class="wf-label">${__("Quantity")}</div>
					<input type="number" min="0" step="any" class="form-control input-sm wf-qty" value="${ware_flow.qty(t.qty)}"></div>
			</div>
			<div class="wf-label">${__("Put it in")}</div>
			<div class="wf-target">${ware_flow.e(t.suggested_location || __("any location with room"))}</div>
			${t.suggestion ? `<div class="wf-muted">${ware_flow.e(t.suggestion)}</div>` : ""}
			${s.other_location ? `<div class="wf-override">
				<div class="wf-label">${__("You scanned {0}. Why not {1}?", [ware_flow.e(s.other_location), ware_flow.e(t.suggested_location)])}</div>
				<select class="form-control input-sm wf-reason">${reasons}</select>
				<button type="button" class="btn btn-primary btn-sm" data-action="confirm_putaway">${__("Put it in {0}", [ware_flow.e(s.other_location)])}</button>
			</div>` : this.prompt(step)}
			<div class="wf-actions">
				<button type="button" class="btn btn-default btn-sm" data-action="back">${__("Back")}</button>
			</div>
		</div>`;
	}

	on_open_putaway(name) {
		this.state.task = (this.state.tasks || []).find((t) => t.name === name);
		this.state.item_raw = null;
		this.state.other_location = null;
		this.render();
	}

	on_back() {
		this.reset();
	}

	scan_putaway(raw) {
		const s = this.state;
		if (!s.task) {
			// scanning the goods at the dock finds their task
			const match = (s.tasks || []).find((t) => t.item_code === raw || t.batch_no === raw);
			if (match) {
				this.on_open_putaway(match.name);
				s.item_raw = raw;
				this.say(__("Found task {0}", [match.name]));
				this.render();
			} else {
				this.say(__("No open putaway for {0}. Tap a task instead.", [raw]), false);
			}
			return;
		}
		if (this.config.require_item_scan && !s.item_raw) {
			s.item_raw = raw;
			this.say(__("Item scanned"));
			this.render();
			return;
		}
		const location = raw.toUpperCase();
		if (s.task.suggested_location && location !== s.task.suggested_location && this.config.overrides) {
			s.other_location = location;
			this.say(__("That isn't the suggested location"), false);
			this.render();
			return;
		}
		this.confirm_putaway(location);
	}

	on_confirm_putaway() {
		this.confirm_putaway(this.state.other_location, this.$view.find(".wf-reason").val());
	}

	async confirm_putaway(location, reason) {
		const s = this.state;
		const qty = flt(this.$view.find(".wf-qty").val());
		const r = await this.act("putaway_confirm", {
			task: s.task.name,
			location,
			qty: qty || null,
			override_reason: reason || null,
			item_scan: s.item_raw || null,
		});
		if (!r) {
			// scan both again: the message says which one was wrong
			s.other_location = null;
			if (this.config.require_item_scan) s.item_raw = null;
			return this.render();
		}
		this.say(__("{0} × {1} put away in {2}", [s.task.item_code, ware_flow.qty(qty || s.task.qty), location]));
		this.state = { tasks: r.queue || [] };
		this.render();
	}

	// ------------------------------------------------------------ picking
	render_pick() {
		const s = this.state;
		if (!s.wave) {
			if (!(s.waves || []).length) return `<div class="wf-empty">${__("No waves to pick right now.")}</div>`;
			return `${this.prompt(__("Pick a wave"))}<div class="wf-list">${s.waves
				.map(
					(w) => `<button type="button" class="wf-row" data-action="open_wave" data-value="${ware_flow.e(w.name)}">
					<span class="wf-row__main"><b>${ware_flow.e(w.name)}</b> ${ware_flow.pill(w.status)}
						<small>${__("{0} picks left", [w.open_lines])}${w.estimated_minutes ? " · ~" + Math.round(w.estimated_minutes) + " " + __("min") : ""}</small></span>
					<span class="wf-row__side">${w.priority !== "Normal" ? ware_flow.pill(w.priority) : ""}
						<span class="wf-progress"><span style="width:${flt(w.progress)}%"></span></span></span>
				</button>`
				)
				.join("")}</div>`;
		}
		const line = s.line;
		const progress = s.progress || {};
		if (!line) {
			return `<div class="wf-card wf-done"><div class="wf-big">${__("Wave picked")}</div>
				<div class="wf-muted">${__("Take the goods to the packing area.")}</div>
				<div class="wf-actions"><button type="button" class="btn btn-primary btn-sm" data-action="back">${__("Next wave")}</button></div></div>`;
		}
		const step = !s.location_ok
			? __("Go to {0} and scan the location", [line.location])
			: this.config.require_item_scan && !s.item_raw
			? __("Scan the item")
			: __("Check the quantity and confirm");
		return `<div class="wf-card">
			<div class="wf-wavebar"><b>${ware_flow.e(s.wave)}</b>
				<span>${__("{0} of {1} picks", [progress.picked_lines || 0, progress.total_lines || 0])}</span>
				<span class="wf-progress"><span style="width:${flt(progress.progress)}%"></span></span></div>
			<div class="wf-label">${__("Location")}</div>
			<div class="wf-target ${s.location_ok ? "ok" : ""}">${ware_flow.e(line.location)}</div>
			<div class="wf-label">${__("Item")}</div>
			<div class="wf-big">${ware_flow.e(line.item_code)}</div>
			<div class="wf-muted">${ware_flow.e(line.item_name || "")}
				${line.batch_no ? " · " + __("Batch") + " " + ware_flow.e(line.batch_no) : ""}
				${line.expiry_date ? " · " + __("Expires") + " " + frappe.datetime.str_to_user(line.expiry_date) : ""}</div>
			<div class="wf-grid">
				<div><div class="wf-label">${__("Pick")}</div>
					<input type="number" min="0" step="any" class="form-control input-sm wf-qty" value="${ware_flow.qty(line.qty)}"></div>
				<div><div class="wf-label">${__("Tote")}</div>
					<input type="text" class="form-control input-sm wf-tote" value="${ware_flow.e(s.tote || "")}" placeholder="${__("optional")}"></div>
			</div>
			<div class="wf-muted">${__("For {0}", [ware_flow.e(line.sales_order)])}</div>
			${this.prompt(step)}
			<div class="wf-actions">
				<button type="button" class="btn btn-default btn-sm" data-action="back">${__("Waves")}</button>
				<button type="button" class="btn btn-danger btn-sm" data-action="short">${__("Short")}</button>
				<button type="button" class="btn btn-primary btn-sm" data-action="confirm_pick" ${s.location_ok ? "" : "disabled"}>${__("Confirm")}</button>
			</div>
		</div>`;
	}

	async on_open_wave(name) {
		this.state.wave = name;
		await this.next_line();
	}

	async next_line() {
		const r = await ware_flow.call("wave_next", { wave: this.state.wave });
		Object.assign(this.state, { line: r.line, progress: r.progress, location_ok: false, item_raw: null });
		this.render();
	}

	scan_pick(raw) {
		const s = this.state;
		if (!s.wave) {
			const wave = (s.waves || []).find((w) => w.name === raw.toUpperCase());
			if (wave) return this.on_open_wave(wave.name);
			return this.say(__("Pick a wave first"), false);
		}
		if (!s.line) return;
		if (!s.location_ok) {
			if (raw.toUpperCase() !== s.line.location) {
				return this.say(__("Wrong location: this pick is in {0}", [s.line.location]), false);
			}
			s.location_ok = true;
			this.say(__("Location OK"));
			return this.render();
		}
		if (this.config.require_item_scan && !s.item_raw) {
			const codes = [s.line.item_code, ...(s.line.barcodes || [])];
			s.item_raw = raw;
			if (codes.includes(raw) && flt(this.$view.find(".wf-qty").val()) === flt(s.line.qty)) {
				// the right item and the full quantity: no need to press Confirm
				return this.confirm_pick();
			}
			this.say(__("Item scanned"));
			return this.render();
		}
		this.say(__("Press Confirm, or Short if there isn't enough"), false);
	}

	async on_confirm_pick() {
		await this.confirm_pick();
	}

	async confirm_pick() {
		const s = this.state;
		const qty = flt(this.$view.find(".wf-qty").val());
		s.tote = (this.$view.find(".wf-tote").val() || "").trim() || s.tote || null;
		const r = await this.act("pick_confirm", {
			wave: s.wave,
			line: s.line.name,
			location: s.line.location,
			qty,
			item_scan: s.item_raw,
			tote: s.tote,
		});
		if (!r) {
			s.item_raw = null;
			return this.render();
		}
		this.say(r.status === "Short" ? __("Short pick recorded") : __("Picked {0} × {1}", [s.line.item_code, ware_flow.qty(qty)]), r.status !== "Short");
		await this.next_line();
	}

	on_short() {
		const s = this.state;
		const d = new frappe.ui.Dialog({
			title: __("Short pick at {0}", [s.line.location]),
			fields: [
				{ fieldname: "found_qty", fieldtype: "Float", label: __("Quantity found"), default: 0 },
				{
					fieldname: "reason",
					fieldtype: "Select",
					label: __("Why"),
					options: (this.config.shorts || []).join("\n"),
					default: "Not Enough",
					reqd: 1,
				},
			],
			primary_action_label: __("Record"),
			primary_action: async (values) => {
				d.hide();
				const r = await this.act("pick_short", { wave: s.wave, line: s.line.name, found_qty: values.found_qty, reason: values.reason });
				if (r) {
					this.say(__("Short pick recorded; the rest is looked for elsewhere"), false);
					await this.next_line();
				}
			},
		});
		d.show();
	}

	// ------------------------------------------------------------ moves
	render_move() {
		const s = this.state;
		const free = `<button type="button" class="btn btn-default btn-sm" data-action="free_move">${__("Move something else")}</button>`;
		if (!s.task) {
			if (!(s.tasks || []).length) return `<div class="wf-empty">${__("No moves waiting.")}</div><div class="wf-actions">${free}</div>`;
			return `${this.prompt(__("Pick a move"))}<div class="wf-list">${s.tasks
				.map(
					(t) => `<button type="button" class="wf-row" data-action="open_move" data-value="${ware_flow.e(t.name)}">
					<span class="wf-row__main"><b>${ware_flow.e(t.item_code)}</b> × ${ware_flow.qty(t.qty)}
						<small>${ware_flow.e(t.from_location)} → ${ware_flow.e(t.to_location)}</small></span>
					<span class="wf-row__side">${ware_flow.pill(t.task_type, t.task_type === "Replenishment" ? "blue" : "gray")}
						${t.priority !== "Normal" ? ware_flow.pill(t.priority) : ""}</span>
				</button>`
				)
				.join("")}</div><div class="wf-actions">${free}</div>`;
		}
		const t = s.task;
		return `<div class="wf-card">
			<div class="wf-label">${__("Take")}</div>
			<div class="wf-big">${ware_flow.e(t.item_code)} × <input type="number" min="0" step="any" class="form-control input-sm wf-qty wf-inline" value="${ware_flow.qty(t.qty)}"></div>
			<div class="wf-muted">${ware_flow.e(t.item_name || "")}${t.batch_no ? " · " + __("Batch") + " " + ware_flow.e(t.batch_no) : ""}</div>
			<div class="wf-grid">
				<div><div class="wf-label">${__("From")}</div><div class="wf-target small">${ware_flow.e(t.from_location)}</div></div>
				<div><div class="wf-label">${__("To")}</div><div class="wf-target small">${ware_flow.e(t.to_location)}</div></div>
			</div>
			${t.reason ? `<div class="wf-muted">${ware_flow.e(t.reason)}</div>` : ""}
			${this.prompt(__("Scan {0} when the goods are there", [t.to_location]))}
			<div class="wf-actions"><button type="button" class="btn btn-default btn-sm" data-action="back">${__("Back")}</button></div>
		</div>`;
	}

	on_open_move(name) {
		this.state.task = (this.state.tasks || []).find((t) => t.name === name);
		this.render();
	}

	async scan_move(raw) {
		const s = this.state;
		if (!s.task) return this.say(__("Pick a move first"), false);
		const r = await this.act("move_confirm", { task: s.task.name, location: raw.toUpperCase(), qty: flt(this.$view.find(".wf-qty").val()) || null });
		if (!r) return;
		this.say(__("Moved to {0}", [s.task.to_location]));
		this.reset();
	}

	on_free_move() {
		const d = new frappe.ui.Dialog({
			title: __("Move stock"),
			fields: [
				{ fieldname: "from_location", fieldtype: "Data", label: __("From location"), reqd: 1 },
				{ fieldname: "item", fieldtype: "Data", label: __("Item (scan)"), reqd: 1 },
				{ fieldname: "qty", fieldtype: "Float", label: __("Quantity (stock units)"), reqd: 1, default: 1 },
				{ fieldname: "to_location", fieldtype: "Data", label: __("To location"), reqd: 1 },
				{ fieldname: "reason", fieldtype: "Small Text", label: __("Why") },
			],
			primary_action_label: __("Move"),
			primary_action: async (v) => {
				const r = await this.act("move_stock", {
					warehouse: this.warehouse,
					from_location: v.from_location.trim().toUpperCase(),
					to_location: v.to_location.trim().toUpperCase(),
					item: v.item.trim(),
					qty: v.qty,
					reason: v.reason,
				});
				if (r) {
					d.hide();
					this.say(__("Moved"));
					this.reset();
				}
			},
		});
		d.show();
	}

	// ------------------------------------------------------------ counting
	render_count() {
		const s = this.state;
		if (!s.count) {
			if (!(s.counts || []).length) return `<div class="wf-empty">${__("No counts to do.")}</div>`;
			return `${this.prompt(__("Pick a count"))}<div class="wf-list">${s.counts
				.map(
					(c) => `<button type="button" class="wf-row" data-action="open_count" data-value="${ware_flow.e(c.name)}">
					<span class="wf-row__main"><b>${ware_flow.e(c.name)}</b> ${ware_flow.pill(c.status)}
						<small>${__("{0} location(s) to count", [c.locations.length])} · ${ware_flow.e(__(c.count_type))}</small></span>
					<span class="wf-row__side">${c.blind_count ? __("blind") : ""}</span>
				</button>`
				)
				.join("")}</div>`;
		}
		if (!s.location) {
			return `${this.prompt(__("Scan the location you are counting"))}<div class="wf-chips">${s.count.locations
				.map((l) => `<button type="button" class="btn btn-default btn-sm" data-action="open_count_location" data-value="${ware_flow.e(l)}">${ware_flow.e(l)}</button>`)
				.join("")}</div>
				<div class="wf-actions"><button type="button" class="btn btn-default btn-sm" data-action="back">${__("Counts")}</button></div>`;
		}
		const rows = s.rows;
		return `<div class="wf-card">
			<div class="wf-label">${__("Counting")}</div>
			<div class="wf-target">${ware_flow.e(s.location)}</div>
			${s.blind ? `<div class="wf-muted">${__("Blind count: count what is really there.")}</div>` : ""}
			<table class="table table-condensed wf-count">
				<thead><tr><th>${__("Item")}</th>${s.blind ? "" : `<th class="text-right">${__("Expected")}</th>`}<th class="text-right">${__("Counted")}</th></tr></thead>
				<tbody>${rows
					.map(
						(r, i) => `<tr class="${r.qty > 0 ? "counted" : ""}">
						<td><b>${ware_flow.e(r.item_code || r.item)}</b> <small>${ware_flow.e(r.item_name || "")}${r.batch_no ? " · " + ware_flow.e(r.batch_no) : ""}</small></td>
						${s.blind ? "" : `<td class="text-right">${r.system_qty == null ? "" : ware_flow.qty(r.system_qty)}</td>`}
						<td class="text-right"><input type="number" min="0" step="any" class="form-control input-sm wf-count-qty" data-index="${i}" value="${ware_flow.qty(r.qty)}"></td>
					</tr>`
					)
					.join("") || `<tr><td colspan="3" class="text-muted">${__("Nothing expected here: scan what you find.")}</td></tr>`}</tbody>
			</table>
			${this.prompt(__("Scan each item (one scan = one unit), or type the quantities"))}
			<div class="wf-actions">
				<button type="button" class="btn btn-default btn-sm" data-action="back_to_locations">${__("Back")}</button>
				<button type="button" class="btn btn-primary btn-sm" data-action="submit_count">${__("Location done")}</button>
			</div>
		</div>`;
	}

	on_open_count(name) {
		this.state.count = (this.state.counts || []).find((c) => c.name === name);
		this.render();
	}

	async on_open_count_location(location) {
		const s = this.state;
		const r = await ware_flow.call("count_location", { cycle_count: s.count.name, location });
		Object.assign(s, {
			location,
			blind: r.blind,
			rows: (r.lines || []).map((l) => Object.assign({}, l, { qty: 0 })),
		});
		this.render();
	}

	on_back_to_locations() {
		this.state.location = null;
		this.render();
	}

	sync_count_inputs() {
		this.$view.find(".wf-count-qty").each((_, el) => {
			const row = this.state.rows[cint(el.dataset.index)];
			if (row) row.qty = flt(el.value);
		});
	}

	scan_count(raw) {
		const s = this.state;
		if (!s.count) return this.say(__("Pick a count first"), false);
		if (!s.location) {
			const location = raw.toUpperCase();
			if (!s.count.locations.includes(location)) return this.say(__("{0} isn't part of this count", [location]), false);
			return this.on_open_count_location(location);
		}
		this.sync_count_inputs();
		const row = s.rows.find((r) => r.item_code === raw || r.batch_no === raw || (r.barcodes || []).includes(raw) || r.item === raw);
		if (row) {
			row.qty = flt(row.qty) + 1;
		} else {
			s.rows.push({ item: raw, item_name: __("not expected here"), qty: 1 });
		}
		this.say(__("{0}: {1}", [row ? row.item_code || row.item : raw, ware_flow.qty(row ? row.qty : 1)]));
		this.render();
	}

	async on_submit_count() {
		const s = this.state;
		this.sync_count_inputs();
		const rows = s.rows
			.filter((r) => r.item_code || r.item)
			.map((r) => (r.item_code ? { item_code: r.item_code, batch_no: r.batch_no, qty: r.qty } : { item: r.item, qty: r.qty }));
		const r = await this.act("count_submit", { cycle_count: s.count.name, location: s.location, rows });
		if (!r) return;
		this.say(r.pending ? __("{0} counted; {1} line(s) left", [s.location, r.pending]) : __("Count finished: {0}", [__(r.status || "")]));
		const counts = await ware_flow.call("count_queue", { warehouse: this.warehouse });
		const count = (counts || []).find((c) => c.name === s.count.name);
		this.state = { counts, count };
		this.render();
	}

	// ------------------------------------------------------------ lookup
	render_lookup() {
		const s = this.state;
		if (!s.found) return this.prompt(__("Scan a location, an item, a batch or a tote to see what is there"));
		const f = s.found;
		const d = s.detail || {};
		let body = "";
		if (d.contents) {
			body = d.contents.length
				? `<table class="table table-condensed"><thead><tr><th>${__("Item")}</th><th>${__("Batch")}</th><th class="text-right">${__("Qty")}</th><th class="text-right">${__("Reserved")}</th></tr></thead><tbody>${d.contents
						.map(
							(c) => `<tr><td><b>${ware_flow.e(c.item_code)}</b> <small>${ware_flow.e(c.item_name || "")}</small></td>
							<td>${ware_flow.e(c.batch_no || "")}${c.expiry_date ? `<br><small>${frappe.datetime.str_to_user(c.expiry_date)}</small>` : ""}</td>
							<td class="text-right">${ware_flow.qty(c.qty)}</td><td class="text-right">${ware_flow.qty(c.reserved_qty)}</td></tr>`
						)
						.join("")}</tbody></table>`
				: `<div class="wf-empty">${__("Empty")}</div>`;
		} else if (d.locations) {
			body = `<div class="wf-muted">${ware_flow.e(d.item_name || "")}</div>${
				d.locations.length
					? `<table class="table table-condensed"><thead><tr><th>${__("Location")}</th><th>${__("Batch")}</th><th class="text-right">${__("Available")}</th></tr></thead><tbody>${d.locations
							.map(
								(l) => `<tr><td><b>${ware_flow.e(l.location)}</b></td><td>${ware_flow.e(l.batch_no || "")}${l.expiry_date ? `<br><small>${frappe.datetime.str_to_user(l.expiry_date)}</small>` : ""}</td>
								<td class="text-right">${ware_flow.qty(l.available_qty)} <small>/ ${ware_flow.qty(l.qty)}</small></td></tr>`
							)
							.join("")}</tbody></table>`
					: `<div class="wf-empty">${__("Not in any location of this warehouse.")}</div>`
			}`;
		} else if (d.handling_unit) {
			const hu = d.handling_unit;
			body = `<div>${ware_flow.pill(hu.status)} ${ware_flow.e(__(hu.type))} ${hu.location ? "· " + ware_flow.e(hu.location) : ""}</div>
				<ul class="wf-plain">${(hu.items || []).map((i) => `<li><b>${ware_flow.e(i.item_code)}</b> × ${ware_flow.qty(i.qty)} ${i.sales_order ? "· " + ware_flow.e(i.sales_order) : ""}</li>`).join("")}</ul>`;
		} else if (f.kind === "Unknown") {
			body = `<div class="wf-empty">${__("WareFlow doesn't know this barcode.")}</div>`;
		} else if (f.doctype) {
			body = `<div>${ware_flow.link(f.doctype, f.value)}</div>`;
		}
		return `<div class="wf-card"><div class="wf-label">${ware_flow.e(__(f.kind))}</div><div class="wf-big">${ware_flow.e(f.value)}</div>
			${f.qty ? `<div class="wf-muted">${__("Quantity in barcode")}: ${ware_flow.qty(f.qty)}</div>` : ""}
			${f.expiry ? `<div class="wf-muted">${__("Expiry in barcode")}: ${frappe.datetime.str_to_user(f.expiry)}</div>` : ""}
			${body}</div>`;
	}

	async scan_lookup(raw) {
		const r = await this.act("scan", { raw, warehouse: this.warehouse });
		if (!r) return;
		this.state = { found: r.scan, detail: r.detail };
		ware_flow.beep(r.scan.kind !== "Unknown");
		this.render();
	}

	// ------------------------------------------------------------ problems
	report_problem() {
		const s = this.state;
		const d = new frappe.ui.Dialog({
			title: __("Report a problem"),
			fields: [
				{
					fieldname: "exception_type",
					fieldtype: "Select",
					label: __("Problem"),
					reqd: 1,
					options: ["Damaged", "Missing Stock", "Unexpected Stock", "Wrong Item", "Location Mismatch", "Over Capacity"].join("\n"),
				},
				{ fieldname: "location", fieldtype: "Data", label: __("Location (scan)"), default: (s.line && s.line.location) || s.location || "" },
				{ fieldname: "item", fieldtype: "Data", label: __("Item (scan)"), default: (s.line && s.line.item_code) || (s.task && s.task.item_code) || "" },
				{ fieldname: "qty", fieldtype: "Float", label: __("Quantity") },
				{ fieldname: "description", fieldtype: "Small Text", label: __("What happened") },
				{ fieldname: "quarantine", fieldtype: "Check", label: __("Move the goods to quarantine"), depends_on: "eval:doc.exception_type=='Damaged'" },
				{ fieldname: "count", fieldtype: "Check", label: __("Count the location") },
			],
			primary_action_label: __("Report"),
			primary_action: async (v) => {
				const r = await ware_flow.call("report_issue", {
					warehouse: this.warehouse,
					exception_type: v.exception_type,
					location: (v.location || "").trim().toUpperCase() || null,
					item: (v.item || "").trim() || null,
					qty: v.qty,
					description: v.description,
					quarantine: v.quarantine ? 1 : 0,
					count: v.count ? 1 : 0,
				});
				if (r && r.ok) {
					d.hide();
					this.say(__("Reported as {0}; a supervisor has been told", [r.name]));
				}
			},
		});
		d.show();
	}
};
