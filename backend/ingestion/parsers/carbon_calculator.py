import math
from decimal import Decimal

# ---------------------------------------------------------
# Standard Emission Factors (kg CO2e per normalized unit)
# ---------------------------------------------------------

EMISSION_FACTORS = {
    # Scope 1: Fuels (per Liter, kg, or m3)
    'FUEL_DIESEL': Decimal('2.68'),         # kg CO2e per Liter
    'FUEL_PETROL': Decimal('2.31'),         # kg CO2e per Liter
    'FUEL_NATURAL_GAS': Decimal('2.02'),    # kg CO2e per m3
    'FUEL_COAL': Decimal('2.42'),           # kg CO2e per kg
    
    # Scope 2: Grid Electricity (kg CO2e per kWh) by Region Code
    'GRID_ELECTRICITY_DE': Decimal('0.35'),    # Germany
    'GRID_ELECTRICITY_US-NY': Decimal('0.23'), # New York
    'GRID_ELECTRICITY_US-CA': Decimal('0.18'), # California
    'GRID_ELECTRICITY_US-TX': Decimal('0.42'), # Texas
    'GRID_ELECTRICITY_DEFAULT': Decimal('0.40'),
    
    # Scope 3: Travel Categories
    'TRAVEL_FLIGHT_ECONOMY': Decimal('0.15'),  # kg CO2e per pass-km
    'TRAVEL_FLIGHT_BUSINESS': Decimal('0.29'), # kg CO2e per pass-km (DEFRA seat capacity adjustment)
    'TRAVEL_FLIGHT_FIRST': Decimal('0.44'),    # kg CO2e per pass-km
    'TRAVEL_FLIGHT_DEFAULT': Decimal('0.18'),
    'TRAVEL_RAIL': Decimal('0.04'),            # kg CO2e per pass-km
    'TRAVEL_CAR_GASOLINE': Decimal('0.17'),    # kg CO2e per km
    'TRAVEL_CAR_ELECTRIC': Decimal('0.05'),    # kg CO2e per km
    'TRAVEL_HOTEL_STAY': Decimal('20.5'),      # kg CO2e per night (avg room footprint)
    
    # Scope 3: Procurement Items (kg CO2e per kg)
    'PROCURE_STEEL': Decimal('1.85'),
    'PROCURE_CEMENT': Decimal('0.92'),
    'PROCURE_PAPER': Decimal('0.65'),
    'PROCURE_DEFAULT': Decimal('0.50'),
}

# ---------------------------------------------------------
# Unit Conversions to Standard Target Units
# ---------------------------------------------------------
# Targets:
# - Volumetric Fuels -> Liters (L)
# - Mass Fuels/Goods -> Kilograms (KG)
# - Electricity -> Kilowatt-hours (kWh)
# - Travel Distance -> Kilometers (KM)

UNIT_CONVERSIONS = {
    # Volumetric (to L)
    'L': Decimal('1.0'),
    'LIT': Decimal('1.0'),
    'LITER': Decimal('1.0'),
    'LITRES': Decimal('1.0'),
    'M3': Decimal('1000.0'),
    'GAL': Decimal('3.78541'),
    'GALLONS': Decimal('3.78541'),
    
    # Mass (to KG)
    'KG': Decimal('1.0'),
    'KILOGRAM': Decimal('1.0'),
    'TO': Decimal('1000.0'), # Tonnes (German code: TO)
    'TON': Decimal('1000.0'),
    'TONNE': Decimal('1000.0'),
    'TONNES': Decimal('1000.0'),
    'LBS': Decimal('0.453592'),
    'POUNDS': Decimal('0.453592'),
    
    # Distance (to KM)
    'KM': Decimal('1.0'),
    'KILOMETERS': Decimal('1.0'),
    'MI': Decimal('1.60934'),
    'MILES': Decimal('1.60934'),
}

# ---------------------------------------------------------
# Geodesic IATA Coordinates Lookup (Haversine Formula)
# ---------------------------------------------------------

IATA_AIRPORTS = {
    'JFK': (40.6413, -73.7781),
    'LHR': (51.4700, -0.4543),
    'LAX': (33.9416, -118.4085),
    'SFO': (37.6213, -122.3790),
    'CDG': (49.0097, 2.5479),
    'DXB': (25.2532, 55.3657),
    'SIN': (1.3644, 103.9915),
    'HND': (35.5494, 139.7798),
    'SYD': (-33.9461, 151.1772),
    'BOM': (19.0896, 72.8656),
    'DEL': (28.5562, 77.1000),
    'FRA': (50.0379, 8.5622),
    'AMS': (52.3105, 4.7683),
}

def calculate_iata_distance(origin, destination):
    """
    Computes great-circle distance between two IATA codes in kilometers using the Haversine formula.
    Returns 0.0 if either code is not in our reference set.
    """
    origin = str(origin).upper().strip()
    destination = str(destination).upper().strip()
    
    if origin not in IATA_AIRPORTS or destination not in IATA_AIRPORTS:
        return 0.0
        
    lat1, lon1 = IATA_AIRPORTS[origin]
    lat2, lon2 = IATA_AIRPORTS[destination]
    
    R = 6371.0  # Earth radius in kilometers
    
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    
    return R * c


def normalize_value(value, unit):
    """
    Normalizes input physical value to standard target units.
    Returns (normalized_value, normalized_unit) or (value, unit) if no conversion rules apply.
    """
    unit_upper = str(unit).upper().strip()
    if unit_upper in UNIT_CONVERSIONS:
        factor = UNIT_CONVERSIONS[unit_upper]
        
        # Determine clean target unit
        if unit_upper in ['L', 'LIT', 'LITER', 'LITRES', 'GAL', 'GALLONS']:
            target_unit = 'L'
        elif unit_upper in ['M3']:
            target_unit = 'm3'
        elif unit_upper in ['KG', 'KILOGRAM', 'TO', 'TON', 'TONNE', 'TONNES', 'LBS', 'POUNDS']:
            target_unit = 'KG'
        elif unit_upper in ['KM', 'KILOMETERS', 'MI', 'MILES']:
            target_unit = 'KM'
        else:
            target_unit = unit_upper
            
        return Decimal(str(value)) * factor, target_unit
        
    return Decimal(str(value)), unit


def compute_fuel_emissions(material_code, normalized_value, normalized_unit):
    """
    Scope 1 and Scope 3 direct fuel and procurement combustion calculations.
    Returns (scope, category, carbon_in_tCO2e)
    """
    mat = str(material_code).upper().strip()
    
    # 1. Scope 1 Stationary Combustion
    if 'DIESEL' in mat:
        factor = EMISSION_FACTORS['FUEL_DIESEL']
        # Convert kg to L if necessary, but assume liters for simplicity
        carbon_kg = normalized_value * factor
        return 'SCOPE_1', 'Stationary Combustion - Diesel', carbon_kg / Decimal('1000.0')
    elif 'PETROL' in mat or 'GASOLINE' in mat:
        factor = EMISSION_FACTORS['FUEL_PETROL']
        carbon_kg = normalized_value * factor
        return 'SCOPE_1', 'Stationary Combustion - Petrol', carbon_kg / Decimal('1000.0')
    elif 'GAS' in mat or 'NATURAL_GAS' in mat:
        factor = EMISSION_FACTORS['FUEL_NATURAL_GAS']
        carbon_kg = normalized_value * factor
        return 'SCOPE_1', 'Stationary Combustion - Natural Gas', carbon_kg / Decimal('1000.0')
    elif 'COAL' in mat:
        factor = EMISSION_FACTORS['FUEL_COAL']
        carbon_kg = normalized_value * factor
        return 'SCOPE_1', 'Stationary Combustion - Coal', carbon_kg / Decimal('1000.0')
        
    # 2. Scope 3 Procurement / Purchased Goods & Services
    elif 'STEEL' in mat:
        factor = EMISSION_FACTORS['PROCURE_STEEL']
        carbon_kg = normalized_value * factor
        return 'SCOPE_3', 'Purchased Goods and Services - Steel', carbon_kg / Decimal('1000.0')
    elif 'CEMENT' in mat:
        factor = EMISSION_FACTORS['PROCURE_CEMENT']
        carbon_kg = normalized_value * factor
        return 'SCOPE_3', 'Purchased Goods and Services - Cement', carbon_kg / Decimal('1000.0')
    elif 'PAPER' in mat:
        factor = EMISSION_FACTORS['PROCURE_PAPER']
        carbon_kg = normalized_value * factor
        return 'SCOPE_3', 'Purchased Goods and Services - Paper', carbon_kg / Decimal('1000.0')
        
    # Default fallback
    factor = EMISSION_FACTORS['PROCURE_DEFAULT']
    carbon_kg = normalized_value * factor
    return 'SCOPE_3', f'Purchased Goods - Other ({material_code})', carbon_kg / Decimal('1000.0')


def compute_electricity_emissions(normalized_value, region):
    """
    Scope 2 Grid Electricity calculations based on geographical region factors.
    Returns calculated carbon in metric tonnes.
    """
    region_key = f"GRID_ELECTRICITY_{str(region).upper().strip()}"
    factor = EMISSION_FACTORS.get(region_key, EMISSION_FACTORS['GRID_ELECTRICITY_DEFAULT'])
    
    # Grid electricity is always in kWh. Output is kg, divide by 1000 for tonnes.
    carbon_kg = normalized_value * factor
    return carbon_kg / Decimal('1000.0')


def compute_travel_emissions(category_type, distance_km, nights=0, travel_class='ECONOMY'):
    """
    Scope 3 Business Travel calculations (Flights, Rail, Hotel).
    """
    category = str(category_type).upper().strip()
    travel_class = str(travel_class).upper().strip()
    
    if 'FLIGHT' in category or 'AIR' in category:
        if travel_class == 'BUSINESS':
            factor = EMISSION_FACTORS['TRAVEL_FLIGHT_BUSINESS']
        elif travel_class == 'FIRST':
            factor = EMISSION_FACTORS['TRAVEL_FLIGHT_FIRST']
        else:
            factor = EMISSION_FACTORS['TRAVEL_FLIGHT_ECONOMY']
            
        carbon_kg = Decimal(str(distance_km)) * factor
        return 'SCOPE_3', f'Business Travel - Flight ({travel_class})', carbon_kg / Decimal('1000.0')
        
    elif 'RAIL' in category or 'TRAIN' in category:
        factor = EMISSION_FACTORS['TRAVEL_RAIL']
        carbon_kg = Decimal(str(distance_km)) * factor
        return 'SCOPE_3', 'Business Travel - Rail', carbon_kg / Decimal('1000.0')
        
    elif 'HOTEL' in category or 'STAY' in category:
        factor = EMISSION_FACTORS['TRAVEL_HOTEL_STAY']
        carbon_kg = Decimal(str(nights)) * factor
        return 'SCOPE_3', 'Business Travel - Hotel Stay', carbon_kg / Decimal('1000.0')
        
    elif 'CAR' in category or 'ROAD' in category:
        if 'ELECTRIC' in travel_class or 'EV' in travel_class:
            factor = EMISSION_FACTORS['TRAVEL_CAR_ELECTRIC']
        else:
            factor = EMISSION_FACTORS['TRAVEL_CAR_GASOLINE']
            
        carbon_kg = Decimal(str(distance_km)) * factor
        return 'SCOPE_3', 'Business Travel - Car Rental', carbon_kg / Decimal('1000.0')
        
    # Default business travel
    factor = EMISSION_FACTORS['TRAVEL_FLIGHT_DEFAULT']
    carbon_kg = Decimal(str(distance_km)) * factor
    return 'SCOPE_3', 'Business Travel - Other', carbon_kg / Decimal('1000.0')
