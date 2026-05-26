# Architectural Trade-Offs & Strategic Exclusions

This document highlights three features we deliberately did not build for this prototype, and the technical and product rationale behind these decisions.

---

## 1. Dynamic External Carbon Factor API Integration (e.g., Climatiq/Clime)
* **What We Excluded**: Active REST integrations with external carbon database APIs.
* **Why**:
  1. **Latency and Performance**: Pulling carbon factors via HTTP requests for every row during bulk file ingestion (which can scale to tens of thousands of rows) creates massive performance bottlenecks and invites ingestion timeouts.
  2. **System Reliability**: It couples our core transaction pipelines to a third-party service, introducing failure points due to network outages, API rate limits, or breaking contract schemas.
  3. **Operational Cost**: These services charge expensive per-request commercial licenses.
* **Our Alternative**: We built a highly performant, localized carbon calculation library (`carbon_calculator.py`) preloaded with standard DEFRA, EPA, and regional grid coefficients. This provides instantaneous, zero-latency, deterministic recalculations suitable for auditing.

---

## 2. Scanned PDF Invoice OCR / LLM Parsing for Utility Bills
* **What We Excluded**: An automated utility portal parser that runs OCR (such as AWS Textract) or multi-modal LLMs to extract data directly from scanned PDF bills.
* **Why**:
  1. **Unreliability and Slop**: Scanned PDF invoices vary wildly across thousands of regional utility providers. OCR coordinate mapping is notoriously brittle (often breaking if the bill layout shifts slightly), and LLM text extraction can introduce silent, non-deterministic hallucinations (e.g., mistaking billing totals for usage, or misinterpreting numeric digits).
  2. **Audit Failures**: Sustainability audits require absolute mathematical traceability. Ingesting data containing unverified extraction errors undermines trust.
* **Our Alternative**: We targeted clean, structured CSV exports pulled directly from utility company customer portals. This ensures 100% accurate numerical inputs, while our backend handles the complex logic of daily-proration splitting and meter-to-facility grid factor mapping.

---

## 3. Multi-Leg Air Travel Connecting Flight Routing Engine
* **What We Excluded**: A complex flight routing engine that queries live airline databases to resolve connecting flight stopovers and intermediate flight legs (e.g., estimating if a JFK-to-BOM ticket stopped in CDG or DXB) when travel exports only provide endpoints.
* **Why**:
  1. **Data Limitations**: Travel booking spreadsheets and API exports from travel agencies (like Concur or Navan) rarely expose individual connection details; they generally summarize trips by the main departure and arrival codes.
  2. **Logic Complexity vs. Value**: Building routing logic requires immense database modeling of global flight networks and airline schedules for little additional precision.
* **Our Alternative**: We implemented a spherical geodesic great-circle (Haversine) distance calculator between origin and destination. Under international GHG accounting guidelines (and DEFRA methodology), direct geodesic approximations are fully accepted standards for Scope 3 emissions estimations, making our local Haversine fallback both standard-compliant and robust.
