frappe.pages['reporte-rentabilidad-clientes'].on_page_load = function(wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('Reporte Rentabilidad de Clientes'),
		single_column: true
	});

	wrapper.rentabilidad_app = new ReporteRentabilidadClientesApp(page, wrapper);
};

class ReporteRentabilidadClientesApp {
	constructor(page, wrapper) {
		this.page = page;
		this.wrapper = wrapper;
		this.active_view = 'overall';
		this.last_data = null;
		this.currency = 'HNL';
		this.search_term = '';
		this.weights = {
			w_billed: 40,
			w_paid: 30,
			w_ontime_speed: 20,
			w_overdue: 10
		};
		this._initializing = true;

		this.setup_header_actions();
		this.setup_ui_layout();
		this.setup_filter_controls();
		this.set_date_range('this_year', false);
		this.bind_events();

		this.initialize_default_company().then(() => {
			this._initializing = false;
			this.load_dashboard_data();
		});
	}

	esc(val) {
		return frappe.utils.escape_html(String(val === null || val === undefined ? '' : val));
	}

	fmt_currency(val) {
		return format_currency(flt(val || 0), this.currency || 'HNL');
	}

	fmt_number(val, decimals) {
		var d = decimals === undefined ? 0 : decimals;
		return flt(val || 0).toLocaleString('es-HN', {
			minimumFractionDigits: d,
			maximumFractionDigits: d
		});
	}

	setup_header_actions() {
		var me = this;
		this.page.set_primary_action(__('Actualizar Panel'), function() {
			me.load_dashboard_data(true);
		}, 'octicon octicon-sync');

		this.page.add_inner_button(__('Este Mes'), function() {
			me.set_date_range('this_month', true);
		});
		this.page.add_inner_button(__('Mes Anterior'), function() {
			me.set_date_range('last_month', true);
		});
		this.page.add_inner_button(__('Últimos 90 Días'), function() {
			me.set_date_range('last_90', true);
		});
		this.page.add_inner_button(__('Año Actual'), function() {
			me.set_date_range('this_year', true);
		});
		this.page.add_inner_button(__('Histórico'), function() {
			me.set_date_range('all', true);
		});

		this.page.add_menu_item(__('Exportar Excel (.xlsx)'), function() {
			me.export_xlsx();
		});
		this.page.add_menu_item(__('Imprimir Panel'), function() {
			window.print();
		});
	}

	setup_ui_layout() {
		var html = `
			<style>
				.leaf-cust-shell {
					font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
					display: flex;
					background: #f4f7fa;
					border-radius: 12px;
					overflow: hidden;
					border: 1px solid #dbe5ec;
					box-shadow: 0 6px 20px rgba(16, 36, 61, 0.06);
					min-height: 78vh;
				}
				.leaf-cust-sidebar {
					width: 235px;
					flex-shrink: 0;
					background: linear-gradient(175deg, #0f233c 0%, #1e3a5f 60%, #1f4e4e 100%);
					color: #fff;
					display: flex;
					flex-direction: column;
					padding: 18px 14px;
				}
				.leaf-cust-brand {
					display: flex;
					align-items: center;
					padding: 4px 8px 16px 8px;
					border-bottom: 1px solid rgba(255,255,255,0.14);
					margin-bottom: 14px;
				}
				.leaf-cust-brand-icon {
					width: 36px;
					height: 36px;
					border-radius: 9px;
					background: linear-gradient(135deg, #7cb342 0%, #558b2f 100%);
					display: flex;
					align-items: center;
					justify-content: center;
					font-size: 16px;
					color: #fff;
					margin-right: 10px;
					flex-shrink: 0;
				}
				.leaf-cust-brand-title {
					font-weight: 700;
					font-size: 13px;
					line-height: 1.25;
				}
				.leaf-cust-brand-sub {
					font-size: 11px;
					color: rgba(255,255,255,0.72);
				}
				.leaf-cust-nav-btn {
					display: flex;
					align-items: center;
					width: 100%;
					text-align: left;
					padding: 10px 12px;
					margin-bottom: 6px;
					border: 0;
					border-radius: 8px;
					background: transparent;
					color: rgba(255,255,255,0.82);
					font-size: 13px;
					font-weight: 600;
					cursor: pointer;
					transition: all 0.15s ease;
				}
				.leaf-cust-nav-btn i {
					width: 20px;
					margin-right: 8px;
					text-align: center;
				}
				.leaf-cust-nav-btn:hover {
					background: rgba(255,255,255,0.1);
					color: #fff;
				}
				.leaf-cust-nav-btn.active {
					background: linear-gradient(90deg, rgba(124,179,66,0.32) 0%, rgba(44,82,130,0.48) 100%);
					color: #fff;
					border-left: 3px solid #8bc34a;
				}
				.leaf-cust-sidebar-foot {
					margin-top: auto;
					padding: 12px 8px 2px 8px;
					border-top: 1px solid rgba(255,255,255,0.14);
					font-size: 11px;
					color: rgba(255,255,255,0.68);
					line-height: 1.45;
				}
				.leaf-cust-main {
					flex: 1;
					min-width: 0;
					padding: 18px 20px;
				}
				.leaf-cust-filters {
					background: #fff;
					border: 1px solid #e1eaf0;
					border-radius: 10px;
					padding: 12px 14px 4px 14px;
					margin-bottom: 16px;
					display: grid;
					grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
					grid-gap: 10px;
				}
				.leaf-cust-filters .multiselect-list .dropdown-menu {
					min-width: 260px;
					max-height: 280px;
					overflow-y: auto;
				}
				.leaf-cust-filters .frappe-control {
					margin-bottom: 6px !important;
				}
				.leaf-kpi-grid {
					display: grid;
					grid-template-columns: repeat(4, minmax(0, 1fr));
					grid-gap: 12px;
					margin-bottom: 16px;
				}
				.leaf-kpi-card {
					background: #fff;
					border: 1px solid #e1eaf0;
					border-radius: 10px;
					padding: 14px 16px;
					position: relative;
					overflow: hidden;
					box-shadow: 0 2px 8px rgba(16, 36, 61, 0.04);
				}
				.leaf-kpi-card::before {
					content: '';
					position: absolute;
					top: 0; left: 0; right: 0;
					height: 3px;
					background: linear-gradient(90deg, #1e3a5f 0%, #7cb342 100%);
				}
				.leaf-kpi-card.green::before {
					background: linear-gradient(90deg, #558b2f 0%, #8bc34a 100%);
				}
				.leaf-kpi-card.amber::before {
					background: linear-gradient(90deg, #d97706 0%, #f59e0b 100%);
				}
				.leaf-kpi-label {
					font-size: 11px;
					font-weight: 700;
					color: #5b7285;
					text-transform: uppercase;
					letter-spacing: 0.4px;
				}
				.leaf-kpi-value {
					font-size: 21px;
					font-weight: 800;
					color: #10243d;
					margin: 6px 0 3px 0;
					line-height: 1.15;
				}
				.leaf-kpi-sub {
					font-size: 11.5px;
					color: #6b7f91;
				}
				.leaf-podium-grid {
					display: grid;
					grid-template-columns: repeat(4, minmax(0, 1fr));
					grid-gap: 12px;
					margin-bottom: 16px;
				}
				.leaf-podium-card {
					background: #fff;
					border: 1px solid #dce6ee;
					border-radius: 10px;
					padding: 13px 14px;
					cursor: pointer;
					transition: transform 0.15s ease, box-shadow 0.15s ease;
				}
				.leaf-podium-card:hover {
					transform: translateY(-2px);
					box-shadow: 0 6px 16px rgba(16, 36, 61, 0.09);
				}
				.leaf-podium-tag {
					display: inline-block;
					font-size: 10.5px;
					font-weight: 700;
					padding: 2px 8px;
					border-radius: 20px;
					margin-bottom: 7px;
					text-transform: uppercase;
				}
				.tag-navy { background: #e6eef7; color: #1e3a5f; }
				.tag-green { background: #e9f5e1; color: #3b6e1c; }
				.tag-teal { background: #e2f3f2; color: #155e63; }
				.tag-amber { background: #fef3c7; color: #92400e; }
				.leaf-podium-name {
					font-weight: 700;
					font-size: 13.5px;
					color: #10243d;
					white-space: nowrap;
					overflow: hidden;
					text-overflow: ellipsis;
				}
				.leaf-podium-metric {
					font-size: 16px;
					font-weight: 800;
					color: #1e3a5f;
					margin-top: 4px;
				}
				.leaf-podium-meta {
					font-size: 11px;
					color: #6b7f91;
					margin-top: 2px;
				}
				.leaf-card {
					background: #fff;
					border: 1px solid #e1eaf0;
					border-radius: 10px;
					padding: 15px 16px;
					margin-bottom: 16px;
					box-shadow: 0 2px 8px rgba(16, 36, 61, 0.03);
				}
				.leaf-card-header {
					display: flex;
					justify-content: space-between;
					align-items: center;
					flex-wrap: wrap;
					margin-bottom: 12px;
				}
				.leaf-card-title {
					font-size: 15px;
					font-weight: 700;
					color: #10243d;
					margin: 0;
				}
				.leaf-card-sub {
					font-size: 12px;
					color: #5b7285;
				}
				.leaf-search-input {
					width: 240px;
					height: 30px;
					padding: 4px 10px;
					border: 1px solid #cfdbe4;
					border-radius: 6px;
					font-size: 12.5px;
				}
				.leaf-table-wrap {
					overflow-x: auto;
				}
				.leaf-rank-table {
					width: 100%;
					border-collapse: collapse;
					font-size: 12.5px;
				}
				.leaf-rank-table th {
					background: #f1f6fa;
					color: #274059;
					font-weight: 700;
					padding: 9px 10px;
					border-bottom: 2px solid #dce6ee;
					white-space: nowrap;
				}
				.leaf-rank-table td {
					padding: 9px 10px;
					border-bottom: 1px solid #edf2f6;
					vertical-align: middle;
				}
				.leaf-rank-table tbody tr {
					cursor: pointer;
					transition: background 0.12s ease;
				}
				.leaf-rank-table tbody tr:hover {
					background: #f6fbff;
				}
				.leaf-rank-badge {
					display: inline-flex;
					align-items: center;
					justify-content: center;
					width: 24px;
					height: 24px;
					border-radius: 50%;
					font-weight: 700;
					font-size: 11.5px;
					background: #e9eff5;
					color: #1e3a5f;
				}
				.leaf-rank-badge.top1 { background: #f59e0b; color: #fff; }
				.leaf-rank-badge.top2 { background: #64748b; color: #fff; }
				.leaf-rank-badge.top3 { background: #b45309; color: #fff; }
				.leaf-status-pill {
					display: inline-block;
					padding: 2px 8px;
					border-radius: 12px;
					font-size: 11px;
					font-weight: 700;
				}
				.pill-ok { background: #dcfce7; color: #166534; }
				.pill-warn { background: #fef3c7; color: #92400e; }
				.pill-danger { background: #fee2e2; color: #991b1b; }
				.leaf-score-bar {
					width: 72px;
					height: 7px;
					background: #e6eef5;
					border-radius: 4px;
					overflow: hidden;
					display: inline-block;
					vertical-align: middle;
					margin-right: 6px;
				}
				.leaf-score-fill {
					height: 100%;
					background: linear-gradient(90deg, #1e3a5f 0%, #7cb342 100%);
				}
				.text-right { text-align: right; }
				.text-center { text-align: center; }
				.leaf-empty {
					text-align: center;
					padding: 36px 16px;
					color: #6b7f91;
					font-size: 13.5px;
				}
				.leaf-weights-card {
					background: #fff;
					border: 1px solid #d9e6f0;
					border-left: 4px solid #7cb342;
					border-radius: 10px;
					padding: 12px 15px;
					margin-bottom: 16px;
					box-shadow: 0 2px 8px rgba(16, 36, 61, 0.03);
				}
				.leaf-weights-top {
					display: flex;
					justify-content: space-between;
					align-items: center;
					flex-wrap: wrap;
					margin-bottom: 10px;
				}
				.leaf-weights-title {
					font-size: 13px;
					font-weight: 700;
					color: #10243d;
				}
				.leaf-weights-presets {
					display: flex;
					align-items: center;
					flex-wrap: wrap;
					gap: 6px;
				}
				.leaf-preset-btn {
					border: 1px solid #cfdbe4;
					background: #f8fafc;
					color: #1e3a5f;
					border-radius: 6px;
					padding: 3px 9px;
					font-size: 11.5px;
					font-weight: 600;
					cursor: pointer;
				}
				.leaf-preset-btn:hover {
					background: #e6eef7;
				}
				.leaf-weights-grid {
					display: grid;
					grid-template-columns: repeat(4, minmax(0, 1fr)) auto;
					grid-gap: 10px;
					align-items: end;
				}
				.leaf-weight-field label {
					display: block;
					font-size: 11px;
					font-weight: 700;
					color: #4b6277;
					margin-bottom: 4px;
				}
				.leaf-weight-field input {
					width: 100%;
					height: 30px;
					padding: 4px 8px;
					border: 1px solid #cfdbe4;
					border-radius: 6px;
					font-size: 13px;
					font-weight: 700;
					color: #10243d;
				}
				.leaf-weights-apply {
					display: flex;
					align-items: center;
					gap: 8px;
				}
				.leaf-weights-sum {
					font-size: 11.5px;
					font-weight: 700;
					padding: 4px 8px;
					border-radius: 6px;
					background: #dcfce7;
					color: #166534;
					white-space: nowrap;
				}
				.leaf-weights-sum.warn {
					background: #fef3c7;
					color: #92400e;
				}
				.leaf-apply-btn {
					height: 30px;
					padding: 0 12px;
					border: 0;
					border-radius: 6px;
					background: #1e3a5f;
					color: #fff;
					font-size: 12px;
					font-weight: 700;
					cursor: pointer;
					white-space: nowrap;
				}
				.leaf-apply-btn:hover {
					background: #162c49;
				}
				@media (max-width: 1100px) {
					.leaf-cust-filters { grid-template-columns: repeat(3, minmax(0, 1fr)); }
					.leaf-kpi-grid, .leaf-podium-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
					.leaf-weights-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
				}
				@media (max-width: 768px) {
					.leaf-cust-shell { flex-direction: column; }
					.leaf-cust-sidebar { width: 100%; }
					.leaf-cust-filters, .leaf-kpi-grid, .leaf-podium-grid { grid-template-columns: 1fr; }
				}
				@media print {
					.leaf-cust-sidebar, .leaf-cust-filters, .leaf-search-input { display: none !important; }
					.leaf-cust-shell { border: 0; box-shadow: none; }
				}
			</style>

			<div class="leaf-cust-shell">
				<div class="leaf-cust-sidebar">
					<div class="leaf-cust-brand">
						<div class="leaf-cust-brand-icon"><i class="fa fa-trophy"></i></div>
						<div>
							<div class="leaf-cust-brand-title">Rentabilidad Clientes</div>
							<div class="leaf-cust-brand-sub">Panel Ejecutivo Ranking</div>
						</div>
					</div>
					<button class="leaf-cust-nav-btn active" data-view="overall">
						<i class="fa fa-star"></i><span>Top Ventas y Pagos</span>
					</button>
					<button class="leaf-cust-nav-btn" data-view="revenue">
						<i class="fa fa-money"></i><span>Top en Dinero</span>
					</button>
					<button class="leaf-cust-nav-btn" data-view="items">
						<i class="fa fa-cubes"></i><span>Top en Ítems</span>
					</button>
					<button class="leaf-cust-nav-btn" data-view="punctuality">
						<i class="fa fa-clock-o"></i><span>Pagos al Día y Rapidez</span>
					</button>
					<button class="leaf-cust-nav-btn" data-view="weighted">
						<i class="fa fa-sliders"></i><span>Ranking Ponderado</span>
					</button>
					<div class="leaf-cust-sidebar-foot" id="leaf-sidebar-weights-info">
						<strong>Pesos de Criterio:</strong><br>
						1. 40% Facturado<br>
						2. 30% Pagado<br>
						3. 20% Rapidez sin vencer<br>
						4. 10% Sin pago vencido<br><br>
						Haz clic en cualquier cliente para ver su ficha detallada.
					</div>
				</div>

				<div class="leaf-cust-main">
					<div class="leaf-cust-filters" id="leaf-cust-filters"></div>
					<div class="leaf-weights-card" id="leaf-weights-card">
						<div class="leaf-weights-top">
							<div class="leaf-weights-title"><i class="fa fa-sliders"></i> Prioridad y Pesos de Criterio (%) — Ranking General y Ponderado</div>
							<div class="leaf-weights-presets">
								<button type="button" class="leaf-preset-btn" data-preset="gaja">GAJA (40/30/20/10)</button>
								<button type="button" class="leaf-preset-btn" data-preset="sales">Enfoque Ventas (60/20/10/10)</button>
								<button type="button" class="leaf-preset-btn" data-preset="collection">Enfoque Cobranza (20/40/20/20)</button>
							</div>
						</div>
						<div class="leaf-weights-grid">
							<div class="leaf-weight-field">
								<label>1. Cuánto Facturó (%)</label>
								<input type="number" min="0" max="100" step="1" id="leaf-w-billed" value="40">
							</div>
							<div class="leaf-weight-field">
								<label>2. Cuánto Pagó (%)</label>
								<input type="number" min="0" max="100" step="1" id="leaf-w-paid" value="30">
							</div>
							<div class="leaf-weight-field">
								<label>3. Rapidez Sin Vencer (%)</label>
								<input type="number" min="0" max="100" step="1" id="leaf-w-ontime" value="20">
							</div>
							<div class="leaf-weight-field">
								<label>4. Sin Pago Vencido (%)</label>
								<input type="number" min="0" max="100" step="1" id="leaf-w-overdue" value="10">
							</div>
							<div class="leaf-weights-apply">
								<span class="leaf-weights-sum" id="leaf-weights-sum">Total: 100%</span>
								<button type="button" class="leaf-apply-btn" id="leaf-apply-weights">Aplicar Pesos</button>
							</div>
						</div>
					</div>
					<div id="leaf-cust-kpis"></div>
					<div id="leaf-cust-podium"></div>
					<div class="leaf-card" id="leaf-cust-chart-card">
						<div class="leaf-card-header">
							<div>
								<h4 class="leaf-card-title" id="leaf-chart-title">Comparativo Top Clientes</h4>
								<div class="leaf-card-sub" id="leaf-chart-sub"></div>
							</div>
						</div>
						<div id="leaf-cust-chart"></div>
					</div>
					<div class="leaf-card">
						<div class="leaf-card-header">
							<div>
								<h4 class="leaf-card-title" id="leaf-table-title">Ranking de Clientes</h4>
								<div class="leaf-card-sub" id="leaf-table-sub"></div>
							</div>
							<input type="text" class="leaf-search-input" id="leaf-cust-search" placeholder="Filtrar cliente en tabla...">
						</div>
						<div class="leaf-table-wrap" id="leaf-cust-table"></div>
					</div>
				</div>
			</div>
		`;

		$(this.page.body).html(html);
	}

	setup_filter_controls() {
		var me = this;
		var container = $(this.wrapper).find('#leaf-cust-filters');
		var on_change = function() {
			if (!me._initializing) {
				me.load_dashboard_data();
			}
		};

		var make_field = function(df) {
			var wrap = $('<div></div>').appendTo(container);
			var ctrl = frappe.ui.form.make_control({
				df: Object.assign({ change: on_change }, df),
				parent: wrap,
				render_input: true
			});
			return ctrl;
		};

		this.f_company = make_field({
			fieldname: 'company',
			label: __('Compañía'),
			fieldtype: 'Link',
			options: 'Company'
		});
		this.f_from_date = make_field({
			fieldname: 'from_date',
			label: __('Desde'),
			fieldtype: 'Date'
		});
		this.f_to_date = make_field({
			fieldname: 'to_date',
			label: __('Hasta'),
			fieldtype: 'Date'
		});
		this.f_customer_group = make_field({
			fieldname: 'customer_group',
			label: __('Grupo de Cliente'),
			fieldtype: 'Link',
			options: 'Customer Group'
		});
		this.f_territory = make_field({
			fieldname: 'territory',
			label: __('Territorio'),
			fieldtype: 'Link',
			options: 'Territory'
		});
		this.f_naming_series = make_field({
			fieldname: 'naming_series',
			label: __('Series de Facturación'),
			fieldtype: 'MultiSelectList',
			placeholder: __('Todas las series'),
			get_data: function(txt) {
				return new Promise(function(resolve) {
					frappe.call({
						method: 'leaf_develop.account_status.page.reporte_rentabilidad_clientes.reporte_rentabilidad_clientes.get_naming_series_options',
						args: {
							company: me.f_company ? (me.f_company.get_value() || '') : ''
						},
						callback: function(r) {
							var list = r.message || [];
							if (txt) {
								var q = String(txt).toLowerCase();
								list = list.filter(function(item) {
									return (item.value || '').toLowerCase().indexOf(q) !== -1
										|| (item.description || '').toLowerCase().indexOf(q) !== -1;
								});
							}
							resolve(list);
						},
						error: function() {
							resolve([]);
						}
					});
				});
			}
		});
		this.f_top_n = make_field({
			fieldname: 'top_n',
			label: __('Ranking Top'),
			fieldtype: 'Select',
			options: '50\n40\n30\n20\n10',
			default: '20'
		});
		this.f_top_n.set_value('20');
	}

	set_date_range(preset, reload) {
		var now = frappe.datetime.get_today();
		var from_date = '';
		var to_date = now;

		if (preset === 'this_month') {
			from_date = frappe.datetime.month_start();
		} else if (preset === 'last_month') {
			var prev = frappe.datetime.add_months(frappe.datetime.month_start(), -1);
			from_date = prev;
			to_date = frappe.datetime.add_days(frappe.datetime.month_start(), -1);
		} else if (preset === 'last_90') {
			from_date = frappe.datetime.add_days(now, -90);
		} else if (preset === 'this_year') {
			from_date = now.slice(0, 4) + '-01-01';
		} else if (preset === 'all') {
			from_date = '';
			to_date = '';
		}

		var prev_init = this._initializing;
		this._initializing = true;
		this.f_from_date.set_value(from_date);
		this.f_to_date.set_value(to_date);
		this._initializing = prev_init;

		if (reload) {
			this.load_dashboard_data();
		}
	}

	initialize_default_company() {
		var me = this;
		return new Promise(function(resolve) {
			frappe.call({
				method: 'leaf_develop.account_status.page.reporte_rentabilidad_clientes.reporte_rentabilidad_clientes.get_default_company',
				callback: function(r) {
					if (r.message) {
						if (r.message.company) {
							me.f_company.set_value(r.message.company);
						}
						if (r.message.currency) {
							me.currency = r.message.currency;
						}
					}
					resolve();
				},
				error: function() {
					resolve();
				}
			});
		});
	}

	bind_events() {
		var me = this;
		$(this.wrapper).on('click', '.leaf-cust-nav-btn', function() {
			var view = $(this).data('view');
			me.active_view = view;
			$(me.wrapper).find('.leaf-cust-nav-btn').removeClass('active');
			$(this).addClass('active');
			me.render_active_view();
		});

		$(this.wrapper).on('input', '#leaf-cust-search', function() {
			me.search_term = ($(this).val() || '').trim().toLowerCase();
			me.render_table();
		});

		$(this.wrapper).on('click', '.leaf-rank-row, .leaf-podium-card', function() {
			var customer = $(this).data('customer');
			if (customer) {
				me.open_customer_modal(customer);
			}
		});

		$(this.wrapper).on('input', '#leaf-w-billed, #leaf-w-paid, #leaf-w-ontime, #leaf-w-overdue', function() {
			me.update_weights_sum_badge();
		});

		$(this.wrapper).on('click', '#leaf-apply-weights', function() {
			me.read_weights_from_inputs();
			me.load_dashboard_data();
		});

		$(this.wrapper).on('click', '.leaf-preset-btn', function() {
			var preset = $(this).data('preset');
			var map = {
				gaja: [40, 30, 20, 10],
				sales: [60, 20, 10, 10],
				collection: [20, 40, 20, 20]
			};
			var vals = map[preset] || [40, 30, 20, 10];
			$(me.wrapper).find('#leaf-w-billed').val(vals[0]);
			$(me.wrapper).find('#leaf-w-paid').val(vals[1]);
			$(me.wrapper).find('#leaf-w-ontime').val(vals[2]);
			$(me.wrapper).find('#leaf-w-overdue').val(vals[3]);
			me.update_weights_sum_badge();
			me.read_weights_from_inputs();
			me.load_dashboard_data();
		});
	}

	read_weights_from_inputs() {
		this.weights = {
			w_billed: Math.max(flt($(this.wrapper).find('#leaf-w-billed').val()), 0),
			w_paid: Math.max(flt($(this.wrapper).find('#leaf-w-paid').val()), 0),
			w_ontime_speed: Math.max(flt($(this.wrapper).find('#leaf-w-ontime').val()), 0),
			w_overdue: Math.max(flt($(this.wrapper).find('#leaf-w-overdue').val()), 0)
		};
	}

	update_weights_sum_badge() {
		var total =
			Math.max(flt($(this.wrapper).find('#leaf-w-billed').val()), 0) +
			Math.max(flt($(this.wrapper).find('#leaf-w-paid').val()), 0) +
			Math.max(flt($(this.wrapper).find('#leaf-w-ontime').val()), 0) +
			Math.max(flt($(this.wrapper).find('#leaf-w-overdue').val()), 0);
		var badge = $(this.wrapper).find('#leaf-weights-sum');
		badge.text('Total: ' + Math.round(total) + '%');
		if (Math.abs(total - 100) > 0.01) {
			badge.addClass('warn').attr('title', 'Se normalizará automáticamente a 100%');
		} else {
			badge.removeClass('warn').attr('title', '');
		}
	}

	update_sidebar_weights(w) {
		if (!w) return;
		$(this.wrapper).find('#leaf-sidebar-weights-info').html(
			'<strong>Pesos de Criterio:</strong><br>' +
			'1. ' + this.fmt_number(w.billed, 0) + '% Facturado<br>' +
			'2. ' + this.fmt_number(w.paid, 0) + '% Pagado<br>' +
			'3. ' + this.fmt_number(w.ontime_speed, 0) + '% Rapidez sin vencer<br>' +
			'4. ' + this.fmt_number(w.overdue, 0) + '% Sin pago vencido<br><br>' +
			'Haz clic en cualquier cliente para ver su ficha detallada.'
		);
	}

	get_filter_values() {
		var selected_series = this.f_naming_series ? (this.f_naming_series.get_value() || []) : [];
		if (!Array.isArray(selected_series)) {
			selected_series = selected_series ? [selected_series] : [];
		}
		return {
			company: this.f_company.get_value() || '',
			from_date: this.f_from_date.get_value() || '',
			to_date: this.f_to_date.get_value() || '',
			customer_group: this.f_customer_group.get_value() || '',
			territory: this.f_territory.get_value() || '',
			naming_series: selected_series.length ? JSON.stringify(selected_series) : '',
			top_n: cint(this.f_top_n.get_value()) || 20,
			w_billed: this.weights.w_billed,
			w_paid: this.weights.w_paid,
			w_ontime_speed: this.weights.w_ontime_speed,
			w_overdue: this.weights.w_overdue
		};
	}

	load_dashboard_data(force_refresh) {
		var me = this;
		var args = this.get_filter_values();
		if (force_refresh) {
			args.force_refresh = 1;
		}
		$(this.wrapper).find('#leaf-cust-table').html('<div class="leaf-empty"><i class="fa fa-spinner fa-spin"></i> Cargando análisis de clientes...</div>');

		frappe.call({
			method: 'leaf_develop.account_status.page.reporte_rentabilidad_clientes.reporte_rentabilidad_clientes.get_customer_profitability_dashboard',
			args: args,
			callback: function(r) {
				if (r.message) {
					me.last_data = r.message;
					me.currency = r.message.currency || me.currency;
					me.update_sidebar_weights(r.message.weights);
					me.render_kpis();
					me.render_podium();
					me.render_active_view();
				}
			}
		});
	}

	render_kpis() {
		var k = this.last_data.kpis;
		var html = `
			<div class="leaf-kpi-grid">
				<div class="leaf-kpi-card">
					<div class="leaf-kpi-label">Total Facturado</div>
					<div class="leaf-kpi-value">${this.fmt_currency(k.total_billed)}</div>
					<div class="leaf-kpi-sub">${this.fmt_number(k.total_invoices)} facturas · ${this.fmt_number(k.active_customers)} clientes activos</div>
				</div>
				<div class="leaf-kpi-card green">
					<div class="leaf-kpi-label">Total Cobrado</div>
					<div class="leaf-kpi-value">${this.fmt_currency(k.total_paid)}</div>
					<div class="leaf-kpi-sub">Cobranza global: <strong>${this.fmt_number(k.collection_rate, 1)}%</strong></div>
				</div>
				<div class="leaf-kpi-card">
					<div class="leaf-kpi-label">Volumen en Ítems</div>
					<div class="leaf-kpi-value">${this.fmt_number(k.total_units, 2)}</div>
					<div class="leaf-kpi-sub">Unidades facturadas en el período</div>
				</div>
				<div class="leaf-kpi-card amber">
					<div class="leaf-kpi-label">Días Prom. de Pago (DSO)</div>
					<div class="leaf-kpi-value">${this.fmt_number(k.avg_dso_days, 1)} días</div>
					<div class="leaf-kpi-sub">${this.fmt_number(k.customers_up_to_date)} clientes al día · Vencido: ${this.fmt_currency(k.total_overdue)}</div>
				</div>
			</div>
		`;
		$(this.wrapper).find('#leaf-cust-kpis').html(html);
	}

	render_podium() {
		var h = this.last_data.highlights;
		var cards = [
			{
				tag: '#1 Ventas y Pagos',
				tag_cls: 'tag-navy',
				row: h.best_overall,
				metric: h.best_overall ? ('Score ' + this.fmt_number(h.best_overall.composite_score, 1) + ' / 100') : '-',
				meta: h.best_overall ? (this.fmt_currency(h.best_overall.total_paid) + ' cobrado (' + h.best_overall.collection_rate + '%)') : 'Sin datos'
			},
			{
				tag: '#1 Mayor Compra en Dinero',
				tag_cls: 'tag-green',
				row: h.top_revenue,
				metric: h.top_revenue ? this.fmt_currency(h.top_revenue.total_billed) : '-',
				meta: h.top_revenue ? (h.top_revenue.invoice_count + ' facturas · ' + h.top_revenue.sales_share + '% del total') : 'Sin datos'
			},
			{
				tag: '#1 Mayor Compra en Ítems',
				tag_cls: 'tag-teal',
				row: h.top_items,
				metric: h.top_items ? (this.fmt_number(h.top_items.total_qty, 2) + ' uds.') : '-',
				meta: h.top_items ? (h.top_items.distinct_items + ' ítems distintos · Top: ' + this.esc(h.top_items.top_item_name)) : 'Sin datos'
			},
			{
				tag: '#1 Más Puntual en Pagos',
				tag_cls: 'tag-amber',
				row: h.most_punctual,
				metric: h.most_punctual ? (h.most_punctual.avg_payment_days !== null ? (this.fmt_number(h.most_punctual.avg_payment_days, 1) + ' días prom.') : 'Al Día') : '-',
				meta: h.most_punctual ? ('Estado: ' + this.esc(h.most_punctual.payment_status) + ' · Cobranza ' + h.most_punctual.collection_rate + '%') : 'Sin datos'
			}
		];

		var html = '<div class="leaf-podium-grid">' + cards.map((c) => {
			var cust_attr = c.row ? ('data-customer="' + this.esc(c.row.customer) + '"') : '';
			var name = c.row ? this.esc(c.row.customer_name) : 'Sin registros';
			return `
				<div class="leaf-podium-card" ${cust_attr}>
					<span class="leaf-podium-tag ${c.tag_cls}">${c.tag}</span>
					<div class="leaf-podium-name" title="${name}">${name}</div>
					<div class="leaf-podium-metric">${c.metric}</div>
					<div class="leaf-podium-meta">${c.meta}</div>
				</div>
			`;
		}).join('') + '</div>';

		$(this.wrapper).find('#leaf-cust-podium').html(html);
	}

	render_active_view() {
		if (!this.last_data) return;
		var show_weights = (this.active_view === 'overall' || this.active_view === 'weighted');
		$(this.wrapper).find('#leaf-weights-card').toggle(show_weights);
		this.render_chart();
		this.render_table();
	}

	render_chart() {
		var chart_el = $(this.wrapper).find('#leaf-cust-chart');
		chart_el.empty();
		var charts = this.last_data.charts;
		var title = '';
		var sub = '';
		var data = null;
		var colors = ['#1e3a5f', '#7cb342'];

		if (this.active_view === 'overall') {
			title = 'Top 10 Clientes: Facturado vs Cobrado';
			sub = 'Comparación directa entre ventas facturadas y monto efectivamente cobrado';
			if (charts.paid_vs_billed.labels.length) {
				data = {
					labels: charts.paid_vs_billed.labels,
					datasets: [
						{ name: 'Facturado', values: charts.paid_vs_billed.billed },
						{ name: 'Cobrado', values: charts.paid_vs_billed.paid }
					]
				};
			}
		} else if (this.active_view === 'revenue') {
			title = 'Top 10 Clientes por Monto Facturado';
			sub = 'Clientes que generan mayor volumen de ventas en dinero';
			colors = ['#1e3a5f'];
			if (charts.revenue.labels.length) {
				data = {
					labels: charts.revenue.labels,
					datasets: [{ name: 'Facturado (' + this.currency + ')', values: charts.revenue.values }]
				};
			}
		} else if (this.active_view === 'items') {
			title = 'Top 10 Clientes por Volumen de Ítems';
			sub = 'Unidades totales compradas en el período seleccionado';
			colors = ['#2a9d8f'];
			if (charts.items.labels.length) {
				data = {
					labels: charts.items.labels,
					datasets: [{ name: 'Unidades', values: charts.items.values }]
				};
			}
		} else if (this.active_view === 'punctuality') {
			title = 'Top 10 Clientes Más Rápidos en Pagar (Días Promedio)';
			sub = 'Menor cantidad de días promedio desde la emisión de factura hasta el pago';
			colors = ['#7cb342'];
			if (charts.punctuality.labels.length) {
				data = {
					labels: charts.punctuality.labels,
					datasets: [{ name: 'Días promedio', values: charts.punctuality.values }]
				};
			}
		} else if (this.active_view === 'weighted') {
			var w = this.last_data.weights || { billed: 40, paid: 30, ontime_speed: 20, overdue: 10 };
			title = 'Top 10 Clientes — Desglose de Score por Criterio Ponderado';
			sub = 'Aporte exacto de puntos (0-100): Facturado (' + w.billed + '%), Pagado (' + w.paid + '%), Rapidez sin vencer (' + w.ontime_speed + '%), Sin vencido (' + w.overdue + '%)';
			colors = ['#1e3a5f', '#7cb342', '#2a9d8f', '#f59e0b'];
			if (charts.weighted_breakdown && charts.weighted_breakdown.labels.length) {
				data = {
					labels: charts.weighted_breakdown.labels,
					datasets: [
						{ name: 'Facturado', values: charts.weighted_breakdown.pts_billed },
						{ name: 'Pagado', values: charts.weighted_breakdown.pts_paid },
						{ name: 'Rapidez sin vencer', values: charts.weighted_breakdown.pts_ontime_speed },
						{ name: 'Sin pago vencido', values: charts.weighted_breakdown.pts_overdue }
					]
				};
			}
		}

		$(this.wrapper).find('#leaf-chart-title').text(title);
		$(this.wrapper).find('#leaf-chart-sub').text(sub);

		if (!data) {
			chart_el.html('<div class="leaf-empty">No hay datos suficientes para graficar en este período.</div>');
			return;
		}

		try {
			new frappe.Chart(chart_el[0], {
				data: data,
				type: 'bar',
				height: 260,
				colors: colors,
				barOptions: {
					spaceRatio: 0.35,
					stacked: this.active_view === 'weighted' ? 1 : 0
				}
			});
		} catch (e) {
			chart_el.html('<div class="leaf-empty">Gráfico no disponible en este navegador.</div>');
		}
	}

	status_badge(status) {
		if (status === 'Al Día') {
			return '<span class="leaf-status-pill pill-ok">Al Día</span>';
		}
		if (status === 'Corriente') {
			return '<span class="leaf-status-pill pill-warn">Corriente</span>';
		}
		return '<span class="leaf-status-pill pill-danger">Vencido</span>';
	}

	rank_badge(idx) {
		var cls = idx === 1 ? 'top1' : (idx === 2 ? 'top2' : (idx === 3 ? 'top3' : ''));
		return '<span class="leaf-rank-badge ' + cls + '">' + idx + '</span>';
	}

	render_table() {
		var rows = (this.last_data && this.last_data.rankings[this.active_view]) || [];
		var top_n = this.last_data ? this.last_data.top_n : 20;

		if (this.search_term) {
			rows = rows.filter((r) => {
				return (
					(r.customer || '').toLowerCase().indexOf(this.search_term) !== -1 ||
					(r.customer_name || '').toLowerCase().indexOf(this.search_term) !== -1 ||
					(r.customer_group || '').toLowerCase().indexOf(this.search_term) !== -1
				);
			});
		}

		var w = (this.last_data && this.last_data.weights) || { billed: 40, paid: 30, ontime_speed: 20, overdue: 10 };
		var titles = {
			overall: ['Ranking Top ' + top_n + ' — Mejores Clientes (Ventas y Pagos)', 'Ordenado por Score ponderado (' + w.billed + '% Facturado, ' + w.paid + '% Pagado, ' + w.ontime_speed + '% Rapidez sin vencer, ' + w.overdue + '% Sin vencido)'],
			revenue: ['Ranking Top ' + top_n + ' — Clientes que Compran Más en Dinero', 'Ordenado por monto total facturado con participación y Pareto acumulado'],
			items: ['Ranking Top ' + top_n + ' — Clientes que Compran Más en Ítems', 'Ordenado por total de unidades facturadas y variedad de artículos'],
			punctuality: ['Ranking Top ' + top_n + ' — Clientes con Pagos al Día y Menor Tiempo de Pago', 'Prioriza clientes sin facturas vencidas y con menor promedio de días de cobro'],
			weighted: ['Ranking Ponderado Top ' + top_n + ' — Desglose por Criterio de Prioridad', 'Puntos obtenidos en cada uno de los 4 criterios configurables (escala 0 a 100)']
		};

		$(this.wrapper).find('#leaf-table-title').text(titles[this.active_view][0]);
		$(this.wrapper).find('#leaf-table-sub').text(titles[this.active_view][1]);

		if (!rows.length) {
			$(this.wrapper).find('#leaf-cust-table').html('<div class="leaf-empty">No se encontraron clientes con los filtros actuales.</div>');
			return;
		}

		var thead = '';
		var tbody = '';

		if (this.active_view === 'overall') {
			thead = `
				<tr>
					<th class="text-center">#</th>
					<th>Cliente</th>
					<th>Grupo</th>
					<th class="text-center">Score</th>
					<th class="text-right">Facturas</th>
					<th class="text-right">Facturado</th>
					<th class="text-right">Cobrado</th>
					<th class="text-right">Pendiente</th>
					<th class="text-right">% Cobranza</th>
					<th class="text-right">Días Pago</th>
					<th class="text-center">Estado</th>
				</tr>`;
			tbody = rows.map((r, i) => `
				<tr class="leaf-rank-row" data-customer="${this.esc(r.customer)}">
					<td class="text-center">${this.rank_badge(i + 1)}</td>
					<td>
						<strong>${this.esc(r.customer_name)}</strong>
						<div style="font-size:11px;color:#6b7f91;">${this.esc(r.customer)}</div>
						${r.cd_overdue_amount > 0.01 ? '<div style="font-size:10.5px;color:#b91c1c;font-weight:700;">Doc. Cliente vencido: ' + this.fmt_currency(r.cd_overdue_amount) + '</div>' : ''}
					</td>
					<td>${this.esc(r.customer_group)}</td>
					<td class="text-center">
						<span class="leaf-score-bar"><span class="leaf-score-fill" style="width:${Math.min(r.composite_score, 100)}%;"></span></span>
						<strong>${this.fmt_number(r.composite_score, 1)}</strong>
					</td>
					<td class="text-right">${this.fmt_number(r.invoice_count)}</td>
					<td class="text-right"><strong>${this.fmt_currency(r.total_billed)}</strong></td>
					<td class="text-right" style="color:#166534;">${this.fmt_currency(r.total_paid)}</td>
					<td class="text-right">${this.fmt_currency(r.outstanding_amount)}</td>
					<td class="text-right">${this.fmt_number(r.collection_rate, 1)}%</td>
					<td class="text-right">${r.avg_payment_days !== null ? (this.fmt_number(r.avg_payment_days, 1) + ' d') : 'N/A'}</td>
					<td class="text-center">${this.status_badge(r.payment_status)}</td>
				</tr>`).join('');
		} else if (this.active_view === 'revenue') {
			thead = `
				<tr>
					<th class="text-center">#</th>
					<th>Cliente</th>
					<th class="text-right">Facturas</th>
					<th class="text-right">Total Facturado</th>
					<th class="text-right">Venta Neta</th>
					<th class="text-right">Ticket Promedio</th>
					<th class="text-right">Cobrado</th>
					<th class="text-right">Pendiente</th>
					<th class="text-right">% Participación</th>
					<th class="text-right">% Acumulado</th>
				</tr>`;
			tbody = rows.map((r, i) => `
				<tr class="leaf-rank-row" data-customer="${this.esc(r.customer)}">
					<td class="text-center">${this.rank_badge(i + 1)}</td>
					<td><strong>${this.esc(r.customer_name)}</strong><div style="font-size:11px;color:#6b7f91;">${this.esc(r.customer_group)}</div></td>
					<td class="text-right">${this.fmt_number(r.invoice_count)}</td>
					<td class="text-right"><strong>${this.fmt_currency(r.total_billed)}</strong></td>
					<td class="text-right">${this.fmt_currency(r.net_billed)}</td>
					<td class="text-right">${this.fmt_currency(r.avg_ticket)}</td>
					<td class="text-right" style="color:#166534;">${this.fmt_currency(r.total_paid)}</td>
					<td class="text-right">${this.fmt_currency(r.outstanding_amount)}</td>
					<td class="text-right">${this.fmt_number(r.sales_share, 2)}%</td>
					<td class="text-right"><strong>${this.fmt_number(r.cumulative_share || 0, 2)}%</strong></td>
				</tr>`).join('');
		} else if (this.active_view === 'items') {
			thead = `
				<tr>
					<th class="text-center">#</th>
					<th>Cliente</th>
					<th class="text-right">Unidades Compradas</th>
					<th class="text-right">Ítems Distintos</th>
					<th class="text-right">Facturas</th>
					<th class="text-right">Ítems / Factura</th>
					<th>Producto Más Comprado</th>
					<th class="text-right">Total Facturado</th>
				</tr>`;
			tbody = rows.map((r, i) => `
				<tr class="leaf-rank-row" data-customer="${this.esc(r.customer)}">
					<td class="text-center">${this.rank_badge(i + 1)}</td>
					<td><strong>${this.esc(r.customer_name)}</strong><div style="font-size:11px;color:#6b7f91;">${this.esc(r.customer_group)}</div></td>
					<td class="text-right"><strong>${this.fmt_number(r.total_qty, 2)}</strong></td>
					<td class="text-right">${this.fmt_number(r.distinct_items)}</td>
					<td class="text-right">${this.fmt_number(r.invoice_count)}</td>
					<td class="text-right">${this.fmt_number(r.upt, 2)}</td>
					<td>${this.esc(r.top_item_name)} <span style="color:#6b7f91;font-size:11px;">(${this.fmt_number(r.top_item_qty, 2)} uds.)</span></td>
					<td class="text-right">${this.fmt_currency(r.total_billed)}</td>
				</tr>`).join('');
		} else if (this.active_view === 'punctuality') {
			thead = `
				<tr>
					<th class="text-center">#</th>
					<th>Cliente</th>
					<th class="text-center">Estado</th>
					<th class="text-right">Días Prom. Pago</th>
					<th class="text-right">% A Tiempo</th>
					<th class="text-right">Fact. Liquidadas</th>
					<th class="text-right">Fact. Vencidas</th>
					<th class="text-right">Monto Vencido</th>
					<th class="text-right">Total Cobrado</th>
					<th class="text-right">Saldo Pendiente</th>
				</tr>`;
			tbody = rows.map((r, i) => `
				<tr class="leaf-rank-row" data-customer="${this.esc(r.customer)}">
					<td class="text-center">${this.rank_badge(i + 1)}</td>
					<td><strong>${this.esc(r.customer_name)}</strong><div style="font-size:11px;color:#6b7f91;">${this.esc(r.customer_group)}</div></td>
					<td class="text-center">${this.status_badge(r.payment_status)}</td>
					<td class="text-right"><strong>${r.avg_payment_days !== null ? (this.fmt_number(r.avg_payment_days, 1) + ' días') : 'N/A'}</strong></td>
					<td class="text-right">${this.fmt_number(r.on_time_rate, 1)}%</td>
					<td class="text-right">${this.fmt_number(r.settled_invoices)}</td>
					<td class="text-right" style="color:${r.overdue_invoices > 0 ? '#b91c1c' : '#166534'};">${this.fmt_number(r.overdue_invoices)}</td>
					<td class="text-right" style="color:${r.overdue_amount > 0 ? '#b91c1c' : '#166534'};">${this.fmt_currency(r.overdue_amount)}</td>
					<td class="text-right">${this.fmt_currency(r.total_paid)}</td>
					<td class="text-right">${this.fmt_currency(r.outstanding_amount)}</td>
				</tr>`).join('');
		} else if (this.active_view === 'weighted') {
			thead = `
				<tr>
					<th class="text-center">#</th>
					<th>Cliente</th>
					<th class="text-center">Score Total</th>
					<th class="text-right">Facturado</th>
					<th class="text-right">1. Pts Fact. (${this.fmt_number(w.billed, 0)}%)</th>
					<th class="text-right">% Pagado</th>
					<th class="text-right">2. Pts Pago (${this.fmt_number(w.paid, 0)}%)</th>
					<th class="text-right">Días Sin Vencer</th>
					<th class="text-right">3. Pts Rapidez (${this.fmt_number(w.ontime_speed, 0)}%)</th>
					<th class="text-right">Pagadas Vencidas</th>
					<th class="text-right">4. Pts Sin Venc. (${this.fmt_number(w.overdue, 0)}%)</th>
					<th class="text-center">Estado</th>
				</tr>`;
			tbody = rows.map((r, i) => `
				<tr class="leaf-rank-row" data-customer="${this.esc(r.customer)}">
					<td class="text-center">${this.rank_badge(i + 1)}</td>
					<td>
						<strong>${this.esc(r.customer_name)}</strong>
						<div style="font-size:11px;color:#6b7f91;">${this.esc(r.customer)}</div>
						${r.cd_overdue_amount > 0.01 ? '<div style="font-size:10.5px;color:#b91c1c;font-weight:700;">Doc. Cliente vencido: ' + this.fmt_currency(r.cd_overdue_amount) + '</div>' : ''}
					</td>
					<td class="text-center">
						<span class="leaf-score-bar"><span class="leaf-score-fill" style="width:${Math.min(r.composite_score, 100)}%;"></span></span>
						<strong>${this.fmt_number(r.composite_score, 1)}</strong>
					</td>
					<td class="text-right">${this.fmt_currency(r.total_billed)}</td>
					<td class="text-right"><strong>${this.fmt_number(r.pts_billed, 1)}</strong></td>
					<td class="text-right">${this.fmt_number(r.collection_rate, 1)}%</td>
					<td class="text-right"><strong>${this.fmt_number(r.pts_paid, 1)}</strong></td>
					<td class="text-right">${r.avg_ontime_payment_days !== null ? (this.fmt_number(r.avg_ontime_payment_days, 1) + ' d') : 'N/A'}</td>
					<td class="text-right"><strong>${this.fmt_number(r.pts_ontime_speed, 1)}</strong></td>
					<td class="text-right" style="color:${(r.paid_late_count + r.overdue_invoices) > 0 ? '#b91c1c' : '#166534'};">${this.fmt_number(r.paid_late_count)} / ${this.fmt_number(r.overdue_invoices)}</td>
					<td class="text-right"><strong>${this.fmt_number(r.pts_overdue, 1)}</strong></td>
					<td class="text-center">${this.status_badge(r.payment_status)}</td>
				</tr>`).join('');
		}

		$(this.wrapper).find('#leaf-cust-table').html(
			'<table class="leaf-rank-table"><thead>' + thead + '</thead><tbody>' + tbody + '</tbody></table>'
		);
	}

	open_customer_modal(customer) {
		var me = this;
		var args = this.get_filter_values();
		args.customer = customer;

		var d = new frappe.ui.Dialog({
			title: __('Detalle de Cliente: {0}', [customer]),
			size: 'large',
			primary_action_label: __('Abrir Ficha de Cliente'),
			primary_action: function() {
				d.hide();
				frappe.set_route('Form', 'Customer', customer);
			}
		});

		d.$body.html('<div class="leaf-empty"><i class="fa fa-spinner fa-spin"></i> Cargando historial del cliente...</div>');
		d.show();

		frappe.call({
			method: 'leaf_develop.account_status.page.reporte_rentabilidad_clientes.reporte_rentabilidad_clientes.get_customer_detail',
			args: {
				customer: customer,
				company: args.company,
				from_date: args.from_date,
				to_date: args.to_date,
				naming_series: args.naming_series
			},
			callback: function(r) {
				if (!r.message) return;
				var info = r.message;
				d.set_title(__('Detalle de Cliente: {0}', [info.customer_name]));

				var inv_rows = (info.invoices || []).map((inv) => `
					<tr>
						<td><a href="#Form/Sales Invoice/${encodeURIComponent(inv.name)}" target="_blank">${me.esc(inv.name)}</a></td>
						<td>${me.esc(inv.posting_date)}</td>
						<td>${me.esc(inv.due_date)}</td>
						<td class="text-right">${me.fmt_currency(inv.grand_total)}</td>
						<td class="text-right">${me.fmt_currency(inv.outstanding_amount)}</td>
						<td>${me.esc(inv.status)}</td>
					</tr>
				`).join('') || '<tr><td colspan="6" class="text-center text-muted">Sin facturas en el período</td></tr>';

				var item_rows = (info.top_items || []).map((it) => `
					<tr>
						<td>${me.esc(it.item_name)} <span class="text-muted">(${me.esc(it.item_code)})</span></td>
						<td class="text-right"><strong>${me.fmt_number(it.total_qty, 2)}</strong></td>
						<td class="text-right">${me.fmt_currency(it.total_amount)}</td>
					</tr>
				`).join('') || '<tr><td colspan="3" class="text-center text-muted">Sin ítems en el período</td></tr>';

				var cd_list = info.customer_documents || [];
				var cd_section = '';
				if (cd_list.length) {
					var cd_rows = cd_list.map((doc) => `
						<tr>
							<td><a href="#Form/Customer Documents/${encodeURIComponent(doc.name)}" target="_blank">${me.esc(doc.name)}</a></td>
							<td>${me.esc(doc.posting_date)}</td>
							<td style="color:#b91c1c;font-weight:700;">${me.esc(doc.due_date)}</td>
							<td class="text-right">${me.fmt_currency(doc.grand_total)}</td>
							<td class="text-right" style="color:#b91c1c;font-weight:700;">${me.fmt_currency(doc.outstanding_amount)}</td>
							<td>${me.esc(doc.status)}</td>
						</tr>
					`).join('');
					cd_section = `
						<h5 style="font-weight:700;color:#991b1b;margin-top:0;">Documentos de Cliente Pendientes (Saldo Migrado)</h5>
						<div style="max-height:180px;overflow-y:auto;margin-bottom:16px;">
							<table class="table table-bordered table-condensed" style="font-size:12px;">
								<thead><tr><th>Documento</th><th>Fecha</th><th>Vencimiento</th><th class="text-right">Total</th><th class="text-right">Saldo Pendiente</th><th>Estado</th></tr></thead>
								<tbody>${cd_rows}</tbody>
							</table>
						</div>
					`;
				}

				d.$body.html(`
					${cd_section}
					<h5 style="font-weight:700;margin-top:0;">Últimas Facturas de Venta</h5>
					<div style="max-height:220px;overflow-y:auto;margin-bottom:16px;">
						<table class="table table-bordered table-condensed" style="font-size:12px;">
							<thead><tr><th>Factura</th><th>Fecha</th><th>Vencimiento</th><th class="text-right">Total</th><th class="text-right">Pendiente</th><th>Estado</th></tr></thead>
							<tbody>${inv_rows}</tbody>
						</table>
					</div>
					<h5 style="font-weight:700;">Top 10 Ítems Comprados</h5>
					<div style="max-height:200px;overflow-y:auto;">
						<table class="table table-bordered table-condensed" style="font-size:12px;">
							<thead><tr><th>Producto</th><th class="text-right">Cantidad</th><th class="text-right">Monto</th></tr></thead>
							<tbody>${item_rows}</tbody>
						</table>
					</div>
				`);
			}
		});
	}

	export_xlsx() {
		var args = this.get_filter_values();
		var query = Object.keys(args).map(function(k) {
			return encodeURIComponent(k) + '=' + encodeURIComponent(args[k]);
		}).join('&');
		var url = '/api/method/leaf_develop.account_status.page.reporte_rentabilidad_clientes.reporte_rentabilidad_clientes.export_customer_profitability_xlsx?' + query;
		window.open(url, '_blank');
	}
}
