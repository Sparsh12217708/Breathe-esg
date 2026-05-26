import csv
import io
from datetime import datetime, timedelta
from decimal import Decimal
from django.utils.dateparse import parse_date
from ingestion.models import Facility, NormalizedEmissionRecord
from .carbon_calculator import normalize_value, compute_electricity_emissions

def parse_utility_csv(csv_content, organization, ingestion_source):
    """
    Parses a CSV string representing utility portal electricity records.
    Implements daily proration to split bills crossing calendar month boundaries.
    """
    records_to_create = []
    
    f = io.StringIO(csv_content.strip())
    reader = csv.reader(f)
    
    try:
        headers = next(reader)
    except StopIteration:
        return []
        
    clean_headers = [h.strip().lower() for h in headers]
    header_indices = {h: idx for idx, h in enumerate(clean_headers)}
    
    # Required columns mapping
    field_mapping = {
        'account_number': ['account_number', 'account', 'acc_no'],
        'meter_number': ['meter_number', 'meter_id', 'meter'],
        'start_date': ['billing_start_date', 'start_date', 'from_date'],
        'end_date': ['billing_end_date', 'end_date', 'to_date'],
        'usage': ['usage_kwh', 'active_usage_kwh', 'usage', 'consumption'],
        'cost': ['total_charges_usd', 'cost', 'amount', 'charges'],
    }
    
    resolved_indices = {}
    for standard_name, options in field_mapping.items():
        for opt in options:
            if opt in header_indices:
                resolved_indices[standard_name] = header_indices[opt]
                break
                
    # Validate columns
    required = ['meter_number', 'start_date', 'end_date', 'usage']
    missing = [r for r in required if r not in resolved_indices]
    if missing:
        raise ValueError(f"Utility Import missing required fields: {', '.join(missing)}. Available: {headers}")

    # Process rows
    for row_idx, row in enumerate(reader, start=2):
        if not row or all(cell.strip() == '' for cell in row):
            continue
            
        raw_payload = {}
        for key, idx in resolved_indices.items():
            if idx < len(row):
                raw_payload[key] = row[idx].strip()
                
        # Fill standard raw details as well
        for col_name, idx in header_indices.items():
            if idx < len(row) and col_name not in raw_payload:
                raw_payload[col_name] = row[idx].strip()
                
        try:
            # 1. Parse Dates
            sd_str = raw_payload.get('start_date', '')
            ed_str = raw_payload.get('end_date', '')
            
            start_date = None
            end_date = None
            
            for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%d.%m.%Y'):
                if not start_date:
                    try:
                        start_date = datetime.strptime(sd_str, fmt).date()
                    except ValueError:
                        pass
                if not end_date:
                    try:
                        end_date = datetime.strptime(ed_str, fmt).date()
                    except ValueError:
                        pass
                        
            if not start_date or not end_date:
                raise ValueError(f"Could not parse dates: Start={sd_str}, End={ed_str}")
                
            # 2. Calculate billing duration
            duration = (end_date - start_date).days + 1
            if duration <= 0:
                raise ValueError("Billing start date cannot be after end date.")
                
            # 3. Numeric Parsing
            raw_usage = raw_payload.get('usage', '0').replace(',', '')
            usage_val = Decimal(raw_usage)
            
            raw_cost = raw_payload.get('cost', '0').replace('$', '').replace(',', '')
            cost_val = Decimal(raw_cost) if raw_cost else Decimal('0')
            
            # Anomaly Checks
            validation_flags = []
            if usage_val < 0:
                validation_flags.append("Negative electricity consumption reported.")
            if usage_val > Decimal('500000'):
                validation_flags.append("Utility electricity consumption spike exceeds 500,000 kWh.")
            if cost_val > 0 and usage_val == 0:
                validation_flags.append("Zero usage reported with non-zero financial billing charges.")
                
            # 4. Lookup Facility and determine Scope 2 grid emission factor
            meter_number = raw_payload.get('meter_number', '')
            facility = None
            region = 'DEFAULT'
            
            if meter_number:
                try:
                    facility = Facility.objects.get(organization=organization, code=meter_number)
                    region = facility.region
                except Facility.DoesNotExist:
                    validation_flags.append(f"Meter ID '{meter_number}' has no mapped Facility in Breathe ESG. Mapped to DEFAULT grid factor.")
            else:
                validation_flags.append("Missing Meter ID.")

            # 5. Calendar Month Proration Splitter
            # If the billing cycle crosses calendar months, split into sub-records!
            # e.g., 2026-01-15 to 2026-02-14 (17 days in Jan, 13 days in Feb)
            # Create a record for each overlapping calendar month.
            daily_usage = usage_val / Decimal(str(duration))
            daily_cost = cost_val / Decimal(str(duration))
            
            # Group overlapping days by their calendar month (YYYY-MM)
            overlap_months = {}
            current_day = start_date
            while current_day <= end_date:
                month_key = (current_day.year, current_day.month)
                overlap_months.setdefault(month_key, []).append(current_day)
                current_day += timedelta(days=1)
                
            # For each distinct month, create a prorated normalized emission record
            for (year, month), days in overlap_months.items():
                days_in_month = len(days)
                prorated_usage = daily_usage * Decimal(str(days_in_month))
                prorated_cost = daily_cost * Decimal(str(days_in_month))
                month_start = days[0]
                month_end = days[-1]
                
                # Normalize values
                normalized_usage, normalized_unit = normalize_value(prorated_usage, 'kWh')
                
                # Compute emissions based on regional carbon factor
                calculated_co2e = compute_electricity_emissions(normalized_usage, region)
                
                # Generate localized warnings
                row_flags = list(validation_flags)
                if len(overlap_months) > 1:
                    row_flags.append(f"Billing record dynamically prorated. Allocating {days_in_month}/{duration} days to {month_start.strftime('%B %Y')}.")
                
                # Add check for overlapping database records
                # Check if there is an approved record for the same meter number that overlaps this start/end date
                if facility:
                    overlaps = NormalizedEmissionRecord.objects.filter(
                        organization=organization,
                        facility=facility,
                        source_type='UTILITY',
                        status='APPROVED',
                        start_date__lte=month_end,
                        end_date__gte=month_start
                    ).exists()
                    if overlaps:
                        row_flags.append("Duplicate check: This billing window overlaps with an already APPROVED database record for this meter.")
                
                record = NormalizedEmissionRecord(
                    organization=organization,
                    facility=facility,
                    source=ingestion_source,
                    source_type='UTILITY',
                    scope='SCOPE_2',
                    category='Purchased Electricity - Grid Grid-mix',
                    original_value=prorated_usage,
                    original_unit='kWh',
                    normalized_value=normalized_usage,
                    normalized_unit=normalized_unit,
                    calculated_co2e=calculated_co2e,
                    start_date=month_start,
                    end_date=month_end,
                    status='PENDING_REVIEW' if not row_flags else 'SUSPICIOUS',
                    validation_flags=row_flags,
                    raw_payload={
                        **raw_payload,
                        '_proration_days_ratio': f"{days_in_month}/{duration}",
                        '_prorated_start': str(month_start),
                        '_prorated_end': str(month_end),
                        '_prorated_cost_usd': str(prorated_cost.quantize(Decimal('0.01')))
                    }
                )
                
                records_to_create.append(record)
                
        except Exception as e:
            record = NormalizedEmissionRecord(
                organization=organization,
                source=ingestion_source,
                source_type='UTILITY',
                scope='SCOPE_2',
                category='Corrupted Utility Row Ingestion',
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
