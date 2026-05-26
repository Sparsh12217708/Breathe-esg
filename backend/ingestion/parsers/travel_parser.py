import csv
import io
from datetime import datetime
from decimal import Decimal
from django.utils.dateparse import parse_date
from ingestion.models import NormalizedEmissionRecord
from .carbon_calculator import calculate_iata_distance, compute_travel_emissions, normalize_value

def parse_travel_csv(csv_content, organization, ingestion_source):
    """
    Parses a CSV string representing corporate travel booking exports.
    Automatically handles geodesic fallback for flight distances based on IATA codes.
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
    
    field_mapping = {
        'trip_id': ['trip_id', 'booking_id', 'id'],
        'date': ['booking_date', 'date', 'travel_date', 'start_date'],
        'transport_type': ['transport_type', 'type', 'category'],
        'origin': ['departure_airport', 'origin', 'from'],
        'destination': ['arrival_airport', 'destination', 'to'],
        'travel_class': ['travel_class', 'class', 'service_class'],
        'distance': ['distance_km', 'distance', 'miles', 'qty'],
        'nights': ['nights', 'hotel_nights', 'duration_days'],
    }
    
    resolved_indices = {}
    for standard_name, options in field_mapping.items():
        for opt in options:
            if opt in header_indices:
                resolved_indices[standard_name] = header_indices[opt]
                break
                
    required = ['transport_type']
    missing = [r for r in required if r not in resolved_indices]
    if missing:
        raise ValueError(f"Travel Import missing required fields: {', '.join(missing)}. Available: {headers}")

    for row_idx, row in enumerate(reader, start=2):
        if not row or all(cell.strip() == '' for cell in row):
            continue
            
        raw_payload = {}
        for key, idx in resolved_indices.items():
            if idx < len(row):
                raw_payload[key] = row[idx].strip()
                
        # Fill rest of raw details
        for col_name, idx in header_indices.items():
            if idx < len(row) and col_name not in raw_payload:
                raw_payload[col_name] = row[idx].strip()
                
        try:
            # 1. Parse Date
            raw_date = raw_payload.get('date', '')
            parsed_date = None
            for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%d.%m.%Y'):
                try:
                    parsed_date = datetime.strptime(raw_date, fmt).date()
                    break
                except ValueError:
                    continue
            if not parsed_date:
                parsed_date = datetime.now().date()
            
            # 2. Parse Transportation details
            transport_type = raw_payload.get('transport_type', 'FLIGHT').upper()
            travel_class = raw_payload.get('travel_class', 'ECONOMY').upper()
            
            validation_flags = []
            distance_km = Decimal('0')
            nights = 0
            original_value = Decimal('0')
            original_unit = ''
            
            # 3. Flight Distance Calculations with Geodesic Fallback
            if 'FLIGHT' in transport_type or 'AIR' in transport_type:
                raw_dist = raw_payload.get('distance', '')
                origin = raw_payload.get('origin', '').upper()
                destination = raw_payload.get('destination', '').upper()
                
                # Retrieve from payload distance field
                if raw_dist:
                    try:
                        distance_km = Decimal(raw_dist.replace(',', ''))
                        original_value = distance_km
                        original_unit = 'KM'
                    except Exception:
                        pass
                
                # Check unit from header for miles to km conversion
                is_miles = any('mile' in h for h in clean_headers)
                if is_miles and distance_km > 0:
                    original_unit = 'MI'
                    distance_km, _ = normalize_value(distance_km, 'MI')
                
                # Geodesic fallback if distance is missing
                if distance_km <= 0 and origin and destination:
                    distance_km = Decimal(str(calculate_iata_distance(origin, destination)))
                    if distance_km > 0:
                        original_value = distance_km
                        original_unit = 'KM'
                        validation_flags.append(f"Missing distance. Geodesically calculated great-circle distance between {origin} and {destination} ({distance_km:.1f} km).")
                    else:
                        distance_km = Decimal('1000.0') # Standard default flight distance
                        original_value = distance_km
                        original_unit = 'KM'
                        validation_flags.append(f"Airport codes '{origin}-{destination}' not found in geodesic library. Fallback distance of 1,000 km applied.")
                elif distance_km <= 0:
                    distance_km = Decimal('1000.0')
                    original_value = distance_km
                    original_unit = 'KM'
                    validation_flags.append("Missing distance and travel endpoints. Mapped to default 1,000 km flight.")
                
                if travel_class not in ['ECONOMY', 'BUSINESS', 'FIRST']:
                    validation_flags.append(f"Unrecognized class '{travel_class}', defaulted to ECONOMY factors.")
                    
                scope, category, calculated_co2e = compute_travel_emissions('FLIGHT', distance_km, travel_class=travel_class)
                normalized_value = distance_km
                normalized_unit = 'KM'
                
            # 4. Hotel Stay calculations
            elif 'HOTEL' in transport_type or 'STAY' in transport_type:
                raw_nights = raw_payload.get('nights', '')
                if raw_nights:
                    try:
                        nights = int(raw_nights)
                    except ValueError:
                        nights = 1
                        validation_flags.append(f"Invalid night count '{raw_nights}', defaulted to 1.")
                else:
                    nights = 1
                    validation_flags.append("Missing hotel nights, defaulted to 1 night.")
                    
                if nights <= 0:
                    validation_flags.append("Negative hotel nights reported.")
                    
                original_value = Decimal(str(nights))
                original_unit = 'NIGHTS'
                
                scope, category, calculated_co2e = compute_travel_emissions('HOTEL', distance_km=0, nights=nights)
                normalized_value = Decimal(str(nights))
                normalized_unit = 'NIGHTS'
                
            # 5. Rail calculations
            elif 'RAIL' in transport_type or 'TRAIN' in transport_type:
                raw_dist = raw_payload.get('distance', '0')
                try:
                    distance_km = Decimal(raw_dist.replace(',', ''))
                except ValueError:
                    distance_km = Decimal('100.0') # default rail trip
                    validation_flags.append(f"Invalid rail distance '{raw_dist}', defaulted to 100 km.")
                
                original_value = distance_km
                original_unit = 'KM'
                normalized_value = distance_km
                normalized_unit = 'KM'
                
                scope, category, calculated_co2e = compute_travel_emissions('RAIL', distance_km=distance_km)
                
            # 6. Car / Road Rental
            else:
                raw_dist = raw_payload.get('distance', '0')
                try:
                    distance_km = Decimal(raw_dist.replace(',', ''))
                except ValueError:
                    distance_km = Decimal('50.0')
                    validation_flags.append(f"Invalid car rental distance '{raw_dist}', defaulted to 50 km.")
                
                original_value = distance_km
                original_unit = 'KM'
                normalized_value = distance_km
                normalized_unit = 'KM'
                
                scope, category, calculated_co2e = compute_travel_emissions('CAR', distance_km=distance_km, travel_class=travel_class)

            # Anomaly Checks
            if original_value > Decimal('20000'):
                validation_flags.append("Abnormally large distance reported for travel line item (>20,000 km).")

            record = NormalizedEmissionRecord(
                organization=organization,
                facility=None, # corporate travel is not facility specific
                source=ingestion_source,
                source_type='TRAVEL',
                scope=scope,
                category=category,
                original_value=original_value,
                original_unit=original_unit,
                normalized_value=normalized_value,
                normalized_unit=normalized_unit,
                calculated_co2e=calculated_co2e,
                start_date=parsed_date,
                end_date=parsed_date,
                status='PENDING_REVIEW' if not validation_flags else 'SUSPICIOUS',
                validation_flags=validation_flags,
                raw_payload=raw_payload
            )
            records_to_create.append(record)
            
        except Exception as e:
            record = NormalizedEmissionRecord(
                organization=organization,
                source=ingestion_source,
                source_type='TRAVEL',
                scope='SCOPE_3',
                category='Corrupted Travel Row Ingestion',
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
