import csv
import io
from datetime import datetime
from decimal import Decimal
from django.utils.dateparse import parse_date
from ingestion.models import Facility, NormalizedEmissionRecord
from .carbon_calculator import normalize_value, compute_fuel_emissions

# German to English column mapping
GERMAN_HEADER_MAP = {
    'buchungsdatum': 'posting_date',
    'werk': 'plant_code',
    'materialnummer': 'material_code',
    'materialbezeichnung': 'description',
    'menge': 'quantity',
    'me': 'unit',
    'belegnummer': 'document_number',
}

def parse_sap_csv(csv_content, organization, ingestion_source):
    """
    Parses a CSV string representing an SAP ALV material/procurement grid export.
    Supports German and English headers.
    """
    records_to_create = []
    
    # Read CSV
    f = io.StringIO(csv_content.strip())
    reader = csv.reader(f)
    
    try:
        headers = next(reader)
    except StopIteration:
        return []
        
    # Clean headers and map
    clean_headers = [h.strip().lower() for h in headers]
    header_indices = {}
    
    for idx, h in enumerate(clean_headers):
        # Match German or English names
        mapped_name = GERMAN_HEADER_MAP.get(h, h)
        header_indices[mapped_name] = idx

    # Validate required columns
    required_cols = ['posting_date', 'plant_code', 'material_code', 'quantity', 'unit']
    missing_cols = [col for col in required_cols if col not in header_indices]
    if missing_cols:
        raise ValueError(f"SAP Import missing required fields: {', '.join(missing_cols)} (Matched headers: {list(header_indices.keys())})")

    # Ingest rows
    for row_idx, row in enumerate(reader, start=2):
        if not row or all(cell.strip() == '' for cell in row):
            continue
            
        validation_flags = []
        raw_payload = {}
        
        # Build raw payload dictionary for reference
        for col_name, idx in header_indices.items():
            if idx < len(row):
                raw_payload[col_name] = row[idx].strip()
                
        try:
            # 1. Parse Date (Buchungsdatum - usually DD.MM.YYYY in German exports)
            raw_date = raw_payload.get('posting_date', '')
            parsed_date = None
            
            # Try DD.MM.YYYY first
            for fmt in ('%d.%m.%Y', '%Y-%m-%d', '%m/%d/%Y'):
                try:
                    parsed_date = datetime.strptime(raw_date, fmt).date()
                    break
                except ValueError:
                    continue
                    
            if not parsed_date:
                parsed_date = parse_date(raw_date)
                if not parsed_date:
                    validation_flags.append(f"Invalid date format: '{raw_date}'. Fallback to today.")
                    parsed_date = datetime.now().date()
            
            # 2. Plant mapping (Werk -> Facility)
            plant_code = raw_payload.get('plant_code', '')
            facility = None
            if plant_code:
                try:
                    facility = Facility.objects.get(organization=organization, code=plant_code)
                except Facility.DoesNotExist:
                    validation_flags.append(f"SAP Plant code '{plant_code}' has no mapped Facility in Breathe ESG.")
            else:
                validation_flags.append("Missing SAP Plant code ('Werk').")
            
            # 3. Numeric parsing and unit normalization
            raw_qty = raw_payload.get('quantity', '0')
            # Handle European decimal commas (e.g. 1.250,50 -> 1250.50)
            if ',' in raw_qty:
                if '.' in raw_qty and raw_qty.index('.') < raw_qty.index(','):
                    # Has thousands dot and decimal comma: 1.250,50
                    raw_qty = raw_qty.replace('.', '').replace(',', '.')
                else:
                    # Single comma: 1250,50
                    raw_qty = raw_qty.replace(',', '.')
                    
            try:
                original_value = Decimal(raw_qty)
            except Exception:
                original_value = Decimal('0')
                validation_flags.append(f"Invalid quantity numerical format: '{raw_qty}'. Defaulted to 0.")
                
            original_unit = raw_payload.get('unit', 'KG')
            
            # Anomaly Checks
            if original_value < 0:
                validation_flags.append("Negative fuel or procurement quantity reported.")
            if original_value > Decimal('500000'):
                validation_flags.append("Extremely high transactional quantity (> 500,000). Verify decimal places.")
                
            # Perform unit normalization
            normalized_val, normalized_unit = normalize_value(original_value, original_unit)
            if normalized_unit == original_unit and original_unit.upper() not in ['KG', 'L', 'M3']:
                validation_flags.append(f"Unsupported unit of measure: '{original_unit}'. Proceeding without conversion.")
            
            # 4. Carbon Emissions Computation
            material_code = raw_payload.get('material_code', '')
            scope, category, calculated_co2e = compute_fuel_emissions(material_code, normalized_val, normalized_unit)
            
            # Assemble model instance
            record = NormalizedEmissionRecord(
                organization=organization,
                facility=facility,
                source=ingestion_source,
                source_type='SAP',
                scope=scope,
                category=category,
                original_value=original_value,
                original_unit=original_unit,
                normalized_value=normalized_val,
                normalized_unit=normalized_unit,
                calculated_co2e=calculated_co2e,
                start_date=parsed_date,
                end_date=parsed_date, # Transactional date
                status='PENDING_REVIEW' if not validation_flags else 'SUSPICIOUS',
                validation_flags=validation_flags,
                raw_payload=raw_payload
            )
            
            records_to_create.append(record)
            
        except Exception as e:
            # Fallback for completely corrupted rows
            record = NormalizedEmissionRecord(
                organization=organization,
                source=ingestion_source,
                source_type='SAP',
                scope='SCOPE_3',
                category='Corrupted SAP Row Ingestion',
                original_value=Decimal('0'),
                original_unit='RAW',
                normalized_value=Decimal('0'),
                normalized_unit='RAW',
                calculated_co2e=Decimal('0'),
                start_date=datetime.now().date(),
                end_date=datetime.now().date(),
                status='SUSPICIOUS',
                validation_flags=[f"Critical failure parsing row: {str(e)}"],
                raw_payload=raw_payload
            )
            records_to_create.append(record)
            
    return records_to_create
