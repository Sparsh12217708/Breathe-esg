# Database Data Model Documentation

This document describes the schema architecture designed for the Breathe ESG platform. It handles strict multi-tenancy, Scope 1/2/3 categorization, source-of-truth tracking, physical unit normalization, and a complete audit ledger.

---

## Entity Relationship Overview

```
 ┌──────────────────┐
 │   Organization   │
 └────────┬─────────┘
          │ 1
          ├─────────────────────────────────────────┐
          │                                         │
          │ 1..*                                    │ 1..*
 ┌────────▼─────────┐                      ┌────────▼────────┐
 │     Facility     │                      │ IngestionSource │
 └────────┬─────────┘                      └────────┬────────┘
          │                                         │
          │ 0..1 (Null for corporate travel)        │ 1
          └─────────────────┬───────────────────────┘
                            │
                            │ 1..*
                ┌───────────▼──────────────┐
                │ NormalizedEmissionRecord │
                └───────────┬──────────────┘
                            │ 1
                            │
                            │ 1..*
                ┌───────────▼──────────────┐
                │      AuditLogEntry       │
                └──────────────────────────┘
```

---

## Data Models Specification

### 1. `Organization`
The foundation for **strict multi-tenancy**. All physical facilities, ingestion logs, and emission records must reference an `Organization`. This prevents cross-tenant data leaks at the query layer.

| Field Name | Data Type | Key Type | Rationale / Rationale |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | Standard surrogate identifier. |
| `name` | CharField(255) | Unique | Business name of the enterprise client. |
| `created_at` | DateTimeField | - | Auto-timestamp. |

---

### 2. `Facility`
Maps physical organizational assets (offices, manufacturing plants, grid nodes) to operational codes found in enterprise files (such as SAP `Werk` codes or electricity meter serials). It is vital for **Scope 2 emissions factors** as it stores the asset's geographical `region`, which maps directly to regional power grid carbon intensity rates.

| Field Name | Data Type | Key Type | Rationale |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | - |
| `organization` | ForeignKey | `Organization` | Multi-tenancy partition key. |
| `name` | CharField(255) | - | Human-readable name (e.g. "Stuttgart Assembly Facility"). |
| `code` | CharField(100) | Unique with Org | Mapped Plant code (SAP `DE01`) or Meter ID (`METER-NY-991`). |
| `region` | CharField(100) | - | Grid region (e.g. `DE` for Germany, `US-NY` for NY Grid) for emissions lookup. |
| `created_at` | DateTimeField | - | Timestamp. |

---

### 3. `IngestionSource`
Enables exact **source-of-truth tracking**. Every data row in our system is mapped back to the specific raw file upload or API feed that created it. It logs metadata such as the filename, the timestamp of the upload, and the analyst who executed it.

| Field Name | Data Type | Key Type | Rationale |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | - |
| `organization` | ForeignKey | `Organization` | Strict tenant separation. |
| `source_type` | CharField(20) | choices | `SAP`, `UTILITY`, or `TRAVEL`. |
| `filename` | CharField(255) | - | Store name of the source spreadsheet or flat-file. |
| `uploaded_at` | DateTimeField | - | Timestamp of when the ingestion process executed. |
| `uploaded_by` | ForeignKey | `django.contrib.auth.User` | Identifies the analyst who imported this batch. |

---

### 4. `NormalizedEmissionRecord`
The core transactional ledger. It stores normalized physical metrics, computed carbon intensity (in metric tonnes of $CO_2e$), activity timeframes, status tags, and anomaly validation lists.

| Field Name | Data Type | Key Type | Rationale |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | - |
| `organization` | ForeignKey | `Organization` | Multi-tenancy boundary. |
| `facility` | ForeignKey | `Facility` (Null Allowed)| Mapped physical asset. Null for travel (Scope 3). |
| `source` | ForeignKey | `IngestionSource` | Source-of-truth trace key (allows locating original files). |
| `source_type` | CharField(20) | choices | `SAP`, `UTILITY`, or `TRAVEL`. |
| `scope` | CharField(15) | choices | `SCOPE_1` (fuels), `SCOPE_2` (electricity), `SCOPE_3` (travel/procure). |
| `category` | CharField(100) | - | Activity description (e.g. "Purchased Electricity - Grid Grid-mix"). |
| `original_value` | DecimalField(18,4)| - | The raw metric input from the client file. |
| `original_unit` | CharField(50) | - | The raw physical unit (e.g. `TO` for German Tonnes, `GAL`, `L`). |
| `normalized_value`| DecimalField(18,4)| - | Converted value in ISO metric units (`L`, `KG`, `kWh`, `KM`). |
| `normalized_unit` | CharField(50) | - | Target standard unit (`L`, `KG`, `kWh`, `KM`). |
| `calculated_co2e` | DecimalField(18,6)| - | Calculated greenhouse footprint in **Metric Tonnes of CO2e**. |
| `start_date` | DateField | - | The start of the activity duration window (prorated by day). |
| `end_date` | DateField | - | The end of the activity duration window. |
| `status` | CharField(20) | choices | `PENDING_REVIEW`, `SUSPICIOUS`, `APPROVED`, `LOCKED`. |
| `validation_flags`| JSONField | - | Array of anomaly warnings (e.g., negative usage, date overlaps). |
| `raw_payload` | JSONField | - | Stores a full copy of the raw source row for audit validation. |
| `created_at` | DateTimeField | - | Audit trail timestamp. |
| `updated_at` | DateTimeField | - | Audit trail timestamp. |

---

### 5. `AuditLogEntry`
An immutable historical ledger. Every manual correction, state shift (such as "Approved" or "Locked"), or administrative override writes a row to this table. It captures a JSON mapping of fields changed (before/after) and a mandatory written justification explaining why the analyst modified the data.

| Field Name | Data Type | Key Type | Rationale |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | - |
| `record` | ForeignKey | `NormalizedEmissionRecord`| Traced back to the specific record changed. |
| `changed_by` | ForeignKey | `User` | User who made the change. |
| `changed_at` | DateTimeField | - | Timestamp of change. |
| `action` | CharField(50) | - | Type of action: `CREATE`, `EDIT`, `APPROVE`, `LOCK`. |
| `changes` | JSONField | - | JSON diff (e.g., `{"original_value": [420.0, 450.0]}`). |
| `justification` | TextField | - | Mandatory text justification describing the reasoning. |

---

## Architectural Rationale

1. **Strict Multi-Tenancy**: Standardizing `Organization` as a foreign key on every primary record guarantees that we can enforce simple query filters (`filter(organization=org)`) across views. Database-level constraints prevent data leaking between enterprise clients.
2. **Audit Non-Destruction**: We never overwrite or delete raw payload data. The `raw_payload` JSON field keeps a permanent copy of the original parsed row exactly as it came from SAP, Concur, or the utility portal. Even if an analyst overrides quantities to correct typos, the raw text is preserved.
3. **Dynamic Recalculation Engine**: When an analyst edits a record, our backend views intercept the payload, isolate the updated value, pass it to the `carbon_calculator.py` engine, and automatically update the `calculated_co2e` value. This ensures that the carbon inventory is dynamically kept in sync with analyst adjustments without manual calculations.
4. **Mandatory Auditor Justification**: To satisfy third-party auditors, manual updates are blocked on the REST API unless an explicit string justification is provided. The `AuditLogEntry` tracks this justification along with the delta, forming a clear, chronological change log.
5. **Locked-State Integrity**: Once a record is marked `LOCKED` (meaning signed-off for audit submission), the database layer blocks all updates to protect data integrity.
