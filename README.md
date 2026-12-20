<div align="center">

<img src="ware_flow/public/images/wareflow-logo.svg" width="72" alt="WareFlow logo">

# WareFlow

**Warehouse management (WMS) on ERPNext**

Bin Locations · Location-Level Stock Ledger · Rule-Based Putaway · Wave Picking with Optimised Routes · Scan-to-Pack · Blind Cycle Counts · Replenishment · Dock Scheduling · Handheld Scanner

![Frappe](https://img.shields.io/badge/Frappe-v14%20%7C%20v15%20%7C%20v16-0089FF?logo=frappe&logoColor=white)
![ERPNext](https://img.shields.io/badge/ERPNext-v14%20%7C%20v15%20%7C%20v16-2F9E44)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-yellow)

</div>

---

ERPNext knows how much stock is in each **warehouse**. A real warehouse also needs to know **where inside it**:
- which aisle, bay and shelf holds every item and batch
- where received goods should be put away
- the shortest walk to pick a set of orders
- whether the shelves still match the books

WareFlow adds that layer on top of ERPNext without replacing anything:
- your Purchase Receipts, Delivery Notes, Stock Entries and Stock Reconciliations stay ERPNext's own
- WareFlow follows every one of them **location by location**
- it adds the floor work around them: putaway, picking, packing, counting and replenishment, on a handheld scanner

## Table of contents

- [Features](#features)
- [How an order flows](#how-an-order-flows)
- [Modules and DocTypes](#modules-and-doctypes)
- [Installation](#installation)
- [Getting started](#getting-started)
- [The location sub-ledger](#the-location-sub-ledger)
- [Putaway rules](#putaway-rules)
- [Pick routes](#pick-routes)
- [Cycle counts](#cycle-counts)
- [Barcodes](#barcodes)
- [Roles and permissions](#roles-and-permissions)
- [Reports and dashboard](#reports-and-dashboard)
- [Automation](#automation)
- [ERPNext integration](#erpnext-integration)
- [Running tests](#running-tests)
- [Project structure](#project-structure)
- [Technical highlights](#technical-highlights)
- [Roadmap](#roadmap)
- [License](#license)

## Features

### Warehouse layout
- **WMS Warehouse** on top of any ERPNext warehouse:
  - a short code (`DC1`) that starts every location code
  - the walking layout: dock position, aisle pitch, bay width, aisle length and whether there is a back cross aisle
  - its own putaway, picking and routing strategies, or the global ones
- **Zones** (Fast Pick, Reserve, Cold Room, Hazardous Cage...) with a storage class and a colour on the map.
- **Locations** with a type:
  - Storage, Pick Face and Bulk
  - Receiving, Staging, Packing, Dock Door, Quarantine and Returns
  - capacity by volume, weight and number of different items; mixed batches allowed or not
  - Active, Blocked (with a reason) or Counting
- **Generate Locations**: aisles `A-D` × bays 1-20 × levels 1-4 in one go, with the floor level as pick faces. Codes like `DC1-B-07-3`, walking coordinates and pick sequence are worked out for you.
- **Standard locations** are created on activation: receiving dock, packing area, unlocated stock and quarantine.
- **Item Profiles**: unit size and weight (volume worked out), case and pallet quantities, storage class, preferred zone, **pick-face slots** with min/max, and the item's ABC velocity class.

### Receiving and putaway
- **Every receipt is followed**: a Purchase Receipt, Purchase Invoice with stock, or Material Receipt lands on the location typed on the row. Otherwise it lands on the **receiving dock**, with a **putaway task**.
- **Putaway suggestions** come from rules, in priority order:
  - match on item, item group, storage class, ABC class, short expiry or large receipts
  - strategies: **Consolidate** (next to the same item), **Fixed Pick Face**, **Nearest Empty** or **Zone Fill**
  - capacity checked by volume, weight, mixed items and mixed batches
  - a receipt too big for one location is split over several tasks
- **The handheld** shows the suggested location. Scanning another location asks for a reason (Full, Blocked, Closer, Item Already There), and the override rate is reported.
- **Dock-to-stock time** is recorded for every task. Over-capacity putaways raise an exception instead of stopping the operator.
- **Dock appointments**:
  - inbound and outbound slots per door, with a clash check and a calendar view
  - arrival, start and finish times; late arrivals and no-shows recorded automatically
  - a confirmation email to the haulier

### Picking
- **Wave Planner**: open Sales Orders due by a date, each marked **Ready / Partial / No Stock** from what is in the locations. Tick the orders and create a wave.
- **Release** a wave:
  - stock is allocated by **FEFO**, **FIFO** or **Fewest Locations**, pick faces before reserve, and expired batches are never picked
  - the stock is **reserved**, so two waves never promise the same units
  - the picks are put in **walking order**: nearest neighbour improved by 2-opt, or S-shape. The route is saved with the distance it saves compared with picking order by order.
- **Pick on the handheld**:
  - go to the location shown and scan it
  - scan the item: GS1 and case barcodes count, and the wrong item is refused
  - confirm the quantity, into a tote if you like
- **Short picks**: say how many were found and why. WareFlow looks for the rest in other locations straight away, adds those picks to the wave, raises an exception and can **count the empty location**.
- **Pick list** print format in route order with location barcodes, and the route drawn on the warehouse map.

### Packing and shipping
- **Pack Station**:
  - scan a tote or an order, then scan each item into the open carton; rows are split per carton
  - close the carton with its type, **weight** (checked against the contents plus tare) and tracking number
  - **carton suggestions** from the item sizes
- **Finish the order**: WareFlow creates the **ERPNext Delivery Note** from the Sales Order (with batches and the packing location on each row) and submits it, so stock leaves the packing area.
- **Shipping labels** (one per carton, with a Code 128 barcode) and a **packing list** print format.
- **Cancelling the Delivery Note** puts the goods back on the packing area.

### Inventory control
- **Cycle counts** by locations, zone, item, ABC class, or from an exception:
  - locations are **frozen** for picking while they are counted
  - **blind counting** (the counter doesn't see the expected quantity)
  - unexpected items found are added
  - lines outside the tolerance (% or value) are **recounted** once
  - posting creates **one ERPNext Stock Reconciliation** and adjusts each location; cancelling it undoes everything
- **Daily count planning**: A items every 30 days, B every 90, C every 180 (configurable). The most overdue locations are counted first.
- **ABC velocity** from 90 days of picks, with slotting advice ("give it a pick face", "free its pick face").
- **Replenishment**: pick faces at or below their minimum get move tasks from reserve stock (FEFO, rounded to full cases), hourly or right after a pick.
- **Moves and quarantine**: move tasks from the desk or the handheld, free moves, and a one-click **move to quarantine** from an exception.
- **Exceptions**: short picks, damage, wrong items, location mismatches, over capacity, unexpected or missing stock, ledger differences, weight mismatches and late arrivals. Each can start its follow-up (a count or a quarantine move) and is resolved with a reason.

### Screens
- **WareFlow Scanner**: one mobile screen for Putaway, Pick, Move, Count and Lookup.
  - works with a keyboard-wedge scanner, the phone camera, or typing
  - beeps and vibrates on errors
  - every scan is logged with its result and response time, including failed ones
- **Pack Station**, **Wave Planner** and **Control Tower** (today's open work, waves in progress, dock schedule, exceptions and picks per hour per picker). They update live.
- **Warehouse Map**: the floor plan drawn from the locations, coloured by fill, zone, ABC class or expiry. Click a rack to see its levels, contents and last movements, or overlay a wave's walking route.

## How an order flows

```mermaid
sequenceDiagram
    participant E as ERPNext
    participant W as WareFlow
    participant O as Operator (handheld)

    E->>W: Purchase Receipt submitted (stock ledger entries)
    W-->>W: Stock on the receiving dock, putaway task with a suggested location
    O->>W: Scan item + location → goods moved to the shelf
    E->>W: Sales Order submitted
    W-->>W: Wave released: FEFO allocation, reservation, route (nearest neighbour + 2-opt)
    O->>W: Scan location + item at each stop → goods moved to the packing area
    O->>W: Scan items into cartons, weigh, close
    W->>E: Delivery Note created and submitted
    E->>W: Stock ledger entries → stock leaves the packing area
```

## Modules and DocTypes

| Module | DocTypes |
|---|---|
| **WMS Setup** | WareFlow Settings, WMS Warehouse, WMS Zone, WMS Location, WMS Item Profile (+ WMS Item Slot), WMS Carton Type |
| **WMS Inbound** | WMS Dock Appointment, WMS Putaway Rule, WMS Putaway Task, WMS Handling Unit (+ items) |
| **WMS Outbound** | WMS Pick Wave (+ WMS Wave Order, WMS Pick Line), WMS Packing (+ WMS Packing Item, WMS Package), WMS Pack Station, WMS Carrier |
| **WMS Inventory** | WMS Location Stock, WMS Stock Ledger, WMS Move Task, WMS Cycle Count (+ WMS Count Line) |
| **WMS Operations** | WMS Operator (+ warehouses), WMS Scan Log, WMS Exception |

29 DocTypes, 5 desk pages, 10 reports, 6 print formats, 8 number cards, 4 charts and the **WareFlow** workspace.

## Installation

Use the branch that matches your bench:

| Branch | Frappe and ERPNext | Python |
|---|---|---|
| [`version-16`](https://github.com/usama425/WareFlow/tree/version-16) | v16 | 3.14 |
| [`version-15`](https://github.com/usama425/WareFlow/tree/version-15) | v15 | 3.10 or newer |
| [`version-14`](https://github.com/usama425/WareFlow/tree/version-14) | v14 | 3.10 or newer |

```bash
cd ~/frappe-bench
bench get-app erpnext --branch version-16      # if not installed yet
bench get-app https://github.com/usama425/WareFlow --branch version-16

bench --site your-site.local install-app erpnext ware_flow
bench --site your-site.local migrate
```

Requirements: Frappe and ERPNext, v14, v15 or v16 (the same version for both).

On install, WareFlow adds:
- **Roles**: WMS Manager, WMS Supervisor, WMS Operator and WMS Inventory Controller.
- **Read access** for those roles to the ERPNext records they work with (Item, Batch, Warehouse, UOM, Sales Order, Delivery Note and, for the office roles, Customer, Supplier, Purchase Order, Purchase Receipt and Stock Reconciliation). These are added as Custom DocPerms, and nothing is removed. Packers need read on the Sales Order because WareFlow maps it to the Delivery Note it creates for them; they don't need ERPNext rights to create Delivery Notes.
- **Custom fields**:
  - a **WMS Location** on Purchase Receipt, Purchase Invoice, Delivery Note and Sales Invoice rows
  - **From / To WMS Location** on Stock Entry rows
  - the **Warehouse Status** and **Pick Wave** of a Sales Order
  - the WareFlow packing on the Delivery Note and the cycle count on the Stock Reconciliation
- **Starter data**: four carton types (Small, Medium, Large, Euro pallet), four carriers, and WareFlow Settings filled from their defaults.

The install works before ERPNext's setup wizard has run; nothing needs a company until you set up a warehouse.

## Getting started

1. **WareFlow Settings**: check the strategies, tolerances and scanning rules (the defaults work).
2. **WMS Warehouse**: pick an ERPNext warehouse, give it a code and save. WareFlow:
   - activates it and creates the standard locations
   - brings the warehouse's current ERPNext stock in on **Unlocated stock**
   - **Sync with ERPNext** can create putaway tasks for that stock
3. **Generate Locations** on the warehouse (e.g. aisles `A-F`, bays 1-12, levels 1-4, pick faces on level 1), and add zones and putaway rules.
4. **Item Profiles** for your items (sizes, weights, case quantities, pick-face slots). Items without one still work, without capacity checks.
5. **WMS Operator** records for your warehouse staff: their warehouses, and what they may do (putaway, pick, pack, move, count).
6. Receive goods in ERPNext. Then put them away, plan waves, pick, pack and count from **WareFlow Scanner**, **Wave Planner** and **Pack Station**.

Want to see it working first? **WareFlow Settings → Load Sample Data** (after ERPNext's setup wizard) builds a sample distribution centre, run through the real flows:
- 4 zones and about 120 locations
- ten items, two of them batch-tracked with expiry
- stock received and mostly put away
- five Sales Orders, a released wave with one short pick, and one order packed and shipped
- a count in progress, dock appointments and an exception

## The location sub-ledger

ERPNext keeps the stock of each warehouse. WareFlow keeps the same stock per **location** in **WMS Location Stock**: one row per location, item and batch, with the quantity and the reserved quantity. Every change is written to **WMS Stock Ledger**.

| ERPNext event | What WareFlow does |
|---|---|
| Stock in (receipt, transfer in, return) | Adds it to the row's location, or the receiving dock with a putaway task |
| Stock out (delivery, issue, transfer out) | Takes it from the row's location, otherwise picked goods first, then pick faces, storage, bulk and the dock last (earliest expiry first) |
| Cancellation | Reverses exactly what was mirrored, from wherever that stock has moved since (e.g. after putaway) |
| Stock Reconciliation made in ERPNext | Brings the location totals in line with ERPNext; differences go to Unlocated stock |
| Stock Reconciliation from a WareFlow count | Adjusts each counted location |
| WareFlow moves (putaway, picks, replenishment) | Moves between locations; ERPNext doesn't see them (the warehouse total is unchanged) |

Batches work on ERPNext 14 (batch on the stock ledger entry) and on 15 and 16 (Serial and Batch Bundles). WareFlow reads whichever is there.

If WareFlow ever has less in its locations than ERPNext ships, the transaction still goes through:
- the difference is booked on Unlocated stock and raised as a **Ledger Difference** exception
- the **WMS Stock Discrepancy** report compares both ledgers item by item and can match them in one click

## Putaway rules

Rules are tried in priority order. The first matching rule with room wins, and the warehouse's default strategy is the fallback.

| Strategy | Where the goods go |
|---|---|
| Consolidate | A location already holding the item (same batch if mixing isn't allowed), else the nearest location with room |
| Fixed Pick Face | The item's pick-face slots up to their maximum, then reserve |
| Nearest Empty | The empty location nearest the dock |
| Zone Fill | The target zone, nearest first |

Room is the smallest of:
- free volume against the location's volume (and the rule's fill limit)
- free weight
- the number of different items allowed

A location's storage class (or its zone's) must match the item's: chilled goods never go to an ambient rack. Each suggestion carries the reason it was chosen.

## Pick routes

Each location has walking coordinates: the aisle's centre line, and the distance along the aisle. A picker walks:
- along an aisle when two picks are in the same aisle
- otherwise out to the **front** or **back** cross aisle (whichever is shorter), across, and in again

On release, a wave's stops are ordered with:
- **nearest neighbour** from the dock, improved by **2-opt** (delta evaluation, O(n²) per pass)
- or the classic **S-shape** traversal

The planned walk ends at the packing area. The wave records:
- the distance, and the distance picking order by order would take
- the percentage saved
- an estimate in minutes (walking speed plus seconds per pick)

The Warehouse Map draws the route over the floor plan.

## Cycle counts

1. **Create** a count (by locations, zone, item, ABC class) or let the scheduler plan one every night from the A/B/C frequencies.
2. **Start**: the expected lines are taken and the locations are frozen (picking skips them).
3. **Count** on the handheld, or key in the printed count sheet. Blind counts hide the expected quantity.
4. **Finish**: lines outside the tolerance (percent or value) go to a **recount**, once.
5. **Post**:
   - within tolerance: posted automatically
   - otherwise an inventory controller approves it
   - one **Stock Reconciliation** is created for the warehouse, and each location is adjusted
6. **Accuracy**: exact-match and within-tolerance accuracy are reported per count, zone, counter and month.

## Barcodes

- **Code 128** (sets B and C, auto-switching for digit runs) drawn as SVG on the server for labels, pick lists, count sheets and shipping labels. It needs no fonts or libraries and prints sharp in PDFs.
- **GS1-128 / GS1 DataMatrix** parsing:
  - GTIN with check digit
  - batch/lot (10), expiry (17) with the GS1 century rule, quantity (30/37) and SSCC (00)
  - both parenthesised and raw (FNC1/GS-separated) scans
- **Item barcodes** from ERPNext (Item Barcode), with their UOM: a case barcode counts a case. GTIN-8/12/13/14 forms of the same code are matched.

## Roles and permissions

| Role | Can |
|---|---|
| WMS Manager | Everything, including settings, warehouses, approving counts and loading sample data |
| WMS Supervisor | Layout, rules, waves, dock appointments, tasks and exceptions |
| WMS Inventory Controller | Counts (including approving and posting), the stock discrepancy repair |
| WMS Operator | The handheld, within the warehouses and task types on their WMS Operator record |

- Operators only see their own warehouses: list views and reports are filtered (`permission_query_conditions`), and every document and API call checks the warehouse.
- Managers, supervisors, inventory controllers and ERPNext's Stock Manager see all warehouses.
- Every API endpoint checks the user's role, warehouse and operator flags.

## Reports and dashboard

| Report | Shows |
|---|---|
| WMS Location Stock | Every location, item and batch with reserved, available, expiry, value and fill |
| WMS Stock Discrepancy | WareFlow's locations against ERPNext's warehouse balance, with a one-click repair |
| WMS Location Utilisation | Occupied and empty locations, average fill and free volume by zone, aisle, level or type |
| WMS Expiry Risk | Batches expired or expiring within N days, by location, with advice |
| WMS Replenishment Needs | Pick faces against min/max, stock on the way and in reserve, what to move |
| WMS Putaway Performance | Putaways, dock-to-stock minutes and suggestion follow rate by day, operator, item or reason |
| WMS Pick Productivity | Picks, units, shorts and picks per hour per picker or day |
| WMS Wave Summary | Every wave's size, planned against order-by-order distance, planned against actual time |
| WMS Count Accuracy | Exact and within-tolerance accuracy, differences and their value |
| WMS ABC Velocity | Pick share and cumulative share per item, A/B/C class and slotting advice |

The **WareFlow** workspace has:
- number cards for putaways and moves waiting, waves picking, orders packed today, open exceptions, counts to approve, today's dock appointments and full locations
- charts of putaways per day, orders shipped, exceptions by type and locations by occupancy

## Automation

| When | What |
|---|---|
| On every ERPNext stock ledger entry | Mirror it into the locations (see above) |
| After a pick | Replenish the pick face if it fell to its minimum |
| Hourly | Replenishment for every pick face; warehouse figures; overdue task alerts to supervisors; no-show dock appointments |
| Daily | ABC classes from the last 90 days of picks; tonight's cycle counts; old scan logs removed |
| 07:00 | Morning digest email for warehouse managers |

Live updates use `frappe.publish_realtime`:
- pages reload when something changes in their warehouse
- supervisors get pop-ups and desk notifications for exceptions and overdue work

Email is optional. A failed email never stops the action that sent it.

## ERPNext integration

- **Hooks, not overrides**:
  - `on_submit` of Stock Ledger Entry, which ERPNext creates for every stock voucher and every cancellation
  - Stock Reconciliation on submit and cancel
  - validation of the location fields on stock documents
  - Delivery Note and Sales Order events
- **Version-aware batch handling**: Serial and Batch Bundles on v15+, `batch_no` on v14, chosen by checking the schema.
- **Real ERPNext documents** for every stock change WareFlow causes:
  - a Delivery Note mapped from the Sales Order when an order is packed
  - a Stock Reconciliation when a count is posted

  WareFlow's own moves inside a warehouse never touch ERPNext.
- **Form extensions** (`doctype_js`):
  - location pickers on Purchase Receipt, Delivery Note and Stock Entry rows
  - the warehouse status and wave on the Sales Order
  - "Manage with WareFlow" on the Warehouse, and the WMS profile on the Item

## Running tests

```bash
bench --site your-site.local set-config allow_tests true
bench --site your-site.local run-tests --app ware_flow
```

The suite covers:
- **`tests/test_calculations.py`**: pure functions, no database needed:
  - walking distances and route planning (nearest neighbour, 2-opt, S-shape)
  - FEFO/FIFO/fewest-locations allocation, putaway rules and capacity
  - carton suggestions and weight checks
  - ABC classes, due counts, variance and tolerance, accuracy, replenishment quantities and dock overlaps
  - Code 128 encoding and GS1 parsing
- **Integration tests** (they need a company from ERPNext's setup wizard and are skipped without one):
  - **ledger**: receipts to the dock with putaway tasks, overrides needing a reason, issues from pick faces first, cancellations after putaway, ERPNext stock reconciliations
  - **picking and packing**: release with reservations and a route, picks to the packing area, short picks re-allocated with an exception and a count, cancelling waves and Sales Orders, packing into two cartons and shipping on a Delivery Note, and cancelling it
  - **counting**: freezing, posting without differences, recount, posting through a Stock Reconciliation and reversing it
  - **setup**: standard locations, generated racking, existing stock brought in, location codes and operator warehouse permissions

## Project structure

```
ware_flow/
├── ware_flow/
│   ├── hooks.py                  # doc_events on ERPNext stock, permissions, scheduler, jinja
│   ├── api.py                    # endpoints for the handheld, pack station, planner, map and control tower
│   ├── install.py                # roles, custom fields, read access, starter data
│   ├── tasks.py                  # hourly, daily and 07:00 jobs
│   ├── utils/
│   │   ├── calculations.py       # pure: routing, allocation, putaway, cartons, ABC, counts
│   │   ├── barcodes.py           # pure: Code 128 SVG, GS1 parsing
│   │   ├── ledger.py             # the location sub-ledger and the ERPNext hooks
│   │   ├── putaway.py  picking.py  packing.py  counting.py  replenishment.py
│   │   ├── scanning.py           # what a barcode is; the scan log
│   │   ├── erpnext.py            # everything read from / written to ERPNext (v14-v16)
│   │   └── permissions.py  issues.py  notify.py  emails.py  velocity.py  layout.py  demo.py
│   ├── wms_setup/                # warehouses, zones, locations, items, cartons; map page; workspace
│   ├── wms_inbound/              # dock appointments, putaway rules and tasks, handling units
│   ├── wms_outbound/             # waves, packing, pack stations, carriers; planner and pack pages
│   ├── wms_inventory/            # location stock, stock ledger, moves, cycle counts
│   ├── wms_operations/           # operators, scan log, exceptions; scanner and control tower pages
│   ├── templates/emails/         # exception, count approval, wave released, dock booking, digest
│   ├── public/                   # shared JS (realtime, beeps, camera), ERPNext form extensions, CSS
│   └── tests/
├── pyproject.toml
└── README.md
```

## Technical highlights

- **A second ledger kept in step with ERPNext's**:
  - balances keyed by a hash of location, item and batch, locked with `SELECT ... FOR UPDATE`
  - an append-only movement ledger
  - exact reversal on cancel, even after the goods moved
  - a WareFlow problem never blocks an ERPNext transaction
- **Real routing**: aisle-aware walking distances with front and back cross aisles, nearest neighbour plus 2-opt, and S-shape. The saving against order-by-order picking is stored on every wave.
- **Allocation with reservations**: FEFO/FIFO/fewest-locations over pick faces and reserve, expired batches excluded, and short picks re-allocated on the spot.
- **Barcodes from first principles**: a Code 128 encoder (with set C compression) rendered as SVG, and a GS1 Application Identifier parser, both pure and unit-tested.
- **A handheld built for the floor**:
  - keyboard-wedge and camera scanning, audio and vibration feedback
  - failed actions roll back to a savepoint, yet every scan is still logged
- **Works on first install**:
  - installs before the setup wizard
  - starter cartons and carriers are created
  - email is optional
  - every scheduled job handles each warehouse on its own
- **Version-checked**: DocTypes, fields, hooks and APIs were verified against Frappe and ERPNext v14, v15 and v16 source, and each branch has its own pins.

## Roadmap

- [ ] Serial-number tracking per location
- [ ] Cross-docking (receipt straight to an outbound wave)
- [ ] Labour standards and engineered time per task
- [ ] Carrier rate shopping and label APIs
- [ ] Offline handheld (service worker queue)

## Screenshots

_Add screenshots of the Scanner, the Warehouse Map with a route, the Wave Planner, the Pack Station and the Control Tower here._

## Contributing

Bug reports, ideas and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup, code style and how to run the tests, and use the [issue forms](https://github.com/usama425/WareFlow/issues/new/choose) to report a bug or request a feature.

Security problems should be reported privately as described in [SECURITY.md](SECURITY.md).

## License

MIT. See [license.txt](license.txt).
