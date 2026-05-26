# Ingestion Decisions & Resolved Ambiguities

This document records the resolved ambiguities, operational choices, and logical tradeoffs implemented in the Breathe ESG prototype.

---

## 1. SAP Fuel & Procurement
* **Choice**: We process a **Flat-File ALV Grid CSV Export** representing a standard inventory movement report (analogous to standard SAP transaction `MB51` or general ledger lines `FBL3N`).
* **Why**: Direct SAP API connections (e.g. OData or RFC/BAPI services) require massive enterprise IT approvals, months of integration, and custom ABAP programming. CSV exports from ALV grids are the dominant, practical way sustainability leads extract historical corporate fuel and procurement transactions.
* **Handled Subset**:
  * English and German headers (translating standard terms like `Buchungsdatum` to Posting Date, `Werk` to Plant Code, `Menge` to Quantity, and `ME` to Unit).
  * European decimal structures (translating `15,5 TO` into `15.5` tonnes).
  * Facility lookup: Plant codes (e.g. `Werk` `DE01`) map to physical Facility assets to tie emissions to geolocated buildings.
  * Validation warning flags for quantities exceeding $500,000$ to catch key-punch errors, and checks for unknown plant codes.
* **Ignored Subset**:
  * We ignore complex inventory movement movement-type codes (e.g. SAP codes like 101, 201, 261). We assume all material entries in the CSV represent active combustion or procurement consumption.
  * We ignore financial cost centers, assuming organization-wide scoping.

---

## 2. Utility Electricity Billing
* **Choice**: We process a **Portal CSV Billing Export** containing meter accounts and billing windows.
* **Why**: Automated utility API integrations (like Urjanet) are costly, and direct utility integrations are limited. Portals are the standard manual mechanism.
* **Calendar Month Proration Resolution**:
  * In the real world, billing periods almost never align with calendar months (e.g., a bill runs from Jan 15 to Feb 14). Sustainability reports, however, require strict calendar-month aggregation.
  * **Our Solution**: We implement a **Daily Proration Splitter**. A bill for $3,000$ kWh over $30$ days yields a daily rate of $100$ kWh. The parser calculates overlapping calendar days and splits the bill into *two* separate database records: $17$ days in January ($1,700$ kWh) and $13$ days in February ($1,300$ kWh). Each gets its own emission calculation and proration warning badge.
* **Regional Emission Factors**:
  * Blended national grid factors are inaccurate for companies operating in states with different grid mixes.
  * **Our Solution**: We look up the `Meter_ID` in the `Facility` database to identify the asset's geographical `region`. We then apply regional factors (e.g., German grid factor `0.35` vs US New York `0.23` vs California `0.18` kg CO2e/kWh), reflecting actual grid carbon intensity.
* **Ignored Subset**:
  * We ignore complex multi-tariff structures (off-peak vs peak demand charges) and power factor charges. We focus exclusively on net consumption (`Usage_kWh`) and total charges.

---

## 3. Corporate Travel Platform
* **Choice**: We process a **Corporate Travel Booking CSV Export** representing standard travel reports from platforms like Concur or Navan.
* **Why**: These platforms are standard across enterprise ecosystems. Ingesting their bulk exports is standard practice.
* **Travel Distance Geodesic Fallback**:
  * Corporate travel exports often omit flight distances, leaving only departure and destination airport codes.
  * **Our Solution**: We build a geodesic great-circle calculator inside `carbon_calculator.py`. Using a pre-mapped dictionary of standard international airport coordinates, we calculate distances using the **Haversine Formula** if they are missing in the source.
* **Class of Service Weighting**:
  * Flight carbon footprints vary heavily by service class because business/first-class seats take up more physical space on a plane (displacing economy seats).
  * **Our Solution**: We apply DEFRA carbon multiplier weights: Economy (`0.15` kg/km), Business (`0.29` kg/km), and First Class (`0.44` kg/km).
* **Ignored Subset**:
  * Ground transport fuel details are ignored if not specified; they fall back to standard gasoline combustion multipliers.
  * Multi-city layovers are treated as single direct flights if represented as single line items in the booking sheet.

---

## 4. Strategic Questions for the PM

If we were in an active sprint, we would clarify the following questions with our Product Manager:
1. **Dynamic Emission Factors Registry**: "Currently, carbon factors are defined in an internal library module. In production, do we need an admin interface to manage and version emission factors over time (e.g. EPA eGRID factors change yearly), or should we connect directly to a third-party carbon factors API (like Climatiq)?"
2. **Facility Mapping Auto-Creation**: "When an SAP file includes a new plant code (`Werk`) or utility bill includes an unknown `Meter_ID`, we currently flag the record as 'Suspicious' and alert the analyst. Should the system automatically create a draft 'Facility' for the analyst to populate later, or should we force administrative registration first?"
3. **Draft Records State Rules**: "Can analysts manually input carbon rows that did not come from files (e.g., manual corrections for missing historical gaps)? If so, how should we represent their source of truth (e.g., marked as 'MANUAL' source type)?"
4. **Locking & Archiving Approvals**: "Once a set of records is locked for audit, who has authorization to unlock them? Do we need a dual-signature sign-off (Sustainability Director + External Auditor) to modify a locked year?"
