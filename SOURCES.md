# Enterprise Ingestion Sources Research & Rationale

This document outlines the real-world research, sample data decisions, and operational failure modes for the three enterprise data sources handled by Breathe ESG.

---

## 1. SAP ERP: Fuel & Procurement Data

### Real-World Research & Learning
SAP exports are notoriously difficult to process. In standard multi-national companies, transactional data for physical assets lives in standard modules (e.g. Materials Management `MM` or Financial G/L account lines `FI`).
* **ALV Grid Formats**: Analysts extract custom reports into ALV grids. In DACH regions or systems configured by European consultants, the headers remain in German.
* **Column Complexity**: German exports use headers like `Buchungsdatum` (Posting Date), `Werk` (Plant code), `Materialnummer` (Material ID), `Menge` (Quantity), and `ME` (Unit of Measure).
* **Number Representation**: European numerical formats use decimal commas and dot thousands-separators (e.g., `15.5` tonnes is represented as `15,5 TO` or `1.250,50 L`).
* **Plant Codes**: SAP uses highly abstract plant codes (e.g. `Werk` `DE01`, `US02`) that carry no geographic information without joining separate master tables (T001W).

### Sample Data Design
Our sample file `sap_fuels_procurement.csv` reflects these learnings:
* Standardized German headers (`Buchungsdatum`, `Werk`, `Materialnummer`, `Materialbezeichnung`, `Menge`, `ME`, `Belegnummer`).
* Mix of Scope 1 Diesel generators (`FUEL_DIESEL` in `L`) and Scope 3 Procurement (`PROCURE_STEEL` in Tonnes `TO` using a decimal comma `15,5`).
* Extreme spike entry (`952,800` Liters) to trigger the `SUSPICIOUS` review flag.
* Mapped and unmapped plant codes to test facility-lookup failure modes.

### Real-World Failure Vectors
* **G/L Accrual Double Counting**: In SAP financial lines (`FBL3N`), transactions represent both actual invoices and reverse-accrual postings. Ingesting both will double-count carbon unless general ledger accounting rules are filtered out.
* **Dynamic Material Codes**: Procurement teams can register new material numbers at any time. Without a fallback categorization engine, new material IDs will fail to map to Scope 3 carbon categories.

---

## 2. Utility Electricity Portals

### Real-World Research & Learning
Utility companies (such as ConEd, PG&E, or Duke Energy) allow customers to pull billing history as CSV spreadsheets from corporate portals.
* **Non-Calendar Billing Cycles**: Utility meters are read in cycles that do not align with calendar months (e.g., Jan 15 to Feb 14).
* **Meter Serial Tracking**: Bills list dynamic meter serial numbers (`Meter_ID`), not facility names. Multiple meters can be active at a single physical facility.
* **Fixed Charges vs Consumption**: Bills include baseline connection charges, demand charges (kW), taxes, and actual energy consumed (kWh). Occasionally, bills are generated for zero usage but have positive charges.

### Sample Data Design
Our sample file `utility_electricity.csv` reflects these learnings:
* Standard utility fields (`Account_Number`, `Meter_ID`, `Billing_Start_Date`, `Billing_End_Date`, `Usage_kWh`, `Total_Charges_USD`).
* Billing cycles spanning calendar months (e.g., Jan 15 to Feb 14) to test our daily-proration monthly split algorithm.
* Multiple meter IDs (Manhattan HQ vs California Lab) to test regional electricity factor lookup.
* A zero-consumption bill with active financial charges ($180.00) to test zero-usage alert triggers.

### Real-World Failure Vectors
* **Meter Retrofits**: When utility companies replace a physical meter, they assign a new serial number. Ingesting the new bill will trigger an "Unknown Meter" warning in Breathe ESG until an administrator maps the new serial in the facility table.
* **Overlapping Bills**: If facilities teams upload overlapping billing dates for the same meter (e.g., a corrected bill and the original bill), a basic ingestion tool will double-count the usage. Our system mitigates this by flagging overlaps against approved database records.

---

## 3. Corporate Travel Platforms (Concur / Navan)

### Real-World Research & Learning
Travel management platforms expose business flight, hotel, and rail bookings via REST APIs or scheduled bulk CSV exports.
* **Missing Distance Data**: Flights are frequently logged only with origin and destination airport IATA codes (e.g., `JFK`, `LHR`), omitting the physical kilometers.
* **Class of Service Carbon Variations**: Seating classes have massively different carbon footprints. Business and First class seats occupy more square footage on the aircraft, displacing economy seats and carrying higher footprint factors.
* **Hotel Nights Tracking**: Hotel stays are computed per room-night, requiring tracking of hotel nights separately from transit distances.

### Sample Data Design
Our sample file `travel_corporate.csv` reflects these learnings:
* Standard travel columns (`Booking_ID`, `Travel_Date`, `Category`, `Origin`, `Destination`, `Travel_Class`, `Qty`, `Duration_Days`).
* Flight from JFK to LHR in `Business` with a missing distance value to test geodesic Haversine fallback calculations and class multipliers.
* Hotel stays with a night duration field to test Category 6 Hotel calculations.
* Rail entries with distance details to test Scope 3 rail factors.

### Real-World Failure Vectors
* **Charter Flights & Rare Airports**: If employees book charter flights to small regional airports (e.g., private airfields not in our localized IATA coordinate dictionary), the geodesic fallback will fail. A live IATA geo-lookup API is required in production to resolve coordinate lookups.
* **Multi-Passenger Bookings**: When a single booking row represents a group reservation (e.g., 5 passengers booked under 1 trip ID), simple parsing can undercount carbon by 5x unless passenger multipliers are integrated.
