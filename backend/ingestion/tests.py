from django.test import TestCase
from django.contrib.auth.models import User
from decimal import Decimal
from datetime import date
from ingestion.models import Organization, Facility, IngestionSource, NormalizedEmissionRecord, AuditLogEntry
from ingestion.parsers.sap_parser import parse_sap_csv
from ingestion.parsers.utility_parser import parse_utility_csv
from ingestion.parsers.travel_parser import parse_travel_csv
from ingestion.parsers.carbon_calculator import calculate_iata_distance, compute_travel_emissions

class BreatheESGTestCase(TestCase):
    def setUp(self):
        # Set up Organizations
        self.org_a = Organization.objects.create(name="Enterprise Alpha")
        self.org_b = Organization.objects.create(name="Enterprise Beta")
        
        # Create a mock user
        self.user = User.objects.create_user(username="analyst_test", password="testpassword")
        
        # Facilities for Org A
        self.facility_de = Facility.objects.create(
            organization=self.org_a,
            name="Munich Factory",
            code="DE01",
            region="DE"
        )
        self.facility_ny = Facility.objects.create(
            organization=self.org_a,
            name="New York Office",
            code="METER-NY-999",
            region="US-NY"
        )

        # Ingestion sources
        self.source_sap = IngestionSource.objects.create(
            organization=self.org_a,
            source_type="SAP",
            filename="sap_fuels_2026.csv",
            uploaded_by=self.user
        )
        self.source_util = IngestionSource.objects.create(
            organization=self.org_a,
            source_type="UTILITY",
            filename="coned_electricity_2026.csv",
            uploaded_by=self.user
        )
        self.source_travel = IngestionSource.objects.create(
            organization=self.org_a,
            source_type="TRAVEL",
            filename="concur_flights_2026.csv",
            uploaded_by=self.user
        )

    def test_sap_parser(self):
        """
        Verify SAP Parser reads German headers, formats dates (DD.MM.YYYY),
        converts European decimal commas, maps plant codes, and calculates carbon.
        """
        sap_csv = """Buchungsdatum,Werk,Materialnummer,Materialbezeichnung,Menge,ME,Belegnummer
25.01.2026,DE01,FUEL_DIESEL,Stationary Diesel Generator,"1.250,50",L,SAP-991823
28.02.2026,UNKNOWN_PLANT,PROCURE_STEEL,Industrial Steel Procurement,500,KG,SAP-991824
"""
        records = parse_sap_csv(sap_csv, self.org_a, self.source_sap)
        self.assertEqual(len(records), 2)
        
        # First record (Diesel stationary)
        rec1 = records[0]
        self.assertEqual(rec1.facility, self.facility_de)
        self.assertEqual(rec1.scope, 'SCOPE_1')
        self.assertEqual(rec1.start_date, date(2026, 1, 25))
        self.assertEqual(rec1.original_value, Decimal('1250.50'))
        self.assertEqual(rec1.normalized_value, Decimal('1250.50'))
        self.assertEqual(rec1.normalized_unit, 'L')
        # diesel factor is 2.68 kg CO2e/L. 1250.50 * 2.68 = 3351.34 kg = 3.35134 tonnes CO2e
        self.assertAlmostEqual(float(rec1.calculated_co2e), 3.35134, places=4)
        self.assertEqual(len(rec1.validation_flags), 0)
        
        # Second record (Unknown facility lookup & Scope 3 Steel procurement)
        rec2 = records[1]
        self.assertIsNone(rec2.facility)
        self.assertEqual(rec2.scope, 'SCOPE_3')
        self.assertEqual(rec2.original_value, Decimal('500'))
        # steel factor is 1.85 kg CO2e/kg. 500 * 1.85 = 925 kg = 0.925 tonnes CO2e
        self.assertAlmostEqual(float(rec2.calculated_co2e), 0.925, places=3)
        self.assertTrue(any("UNKNOWN_PLANT" in f for f in rec2.validation_flags))

    def test_utility_parser_proration(self):
        """
        Verify utility proration split across calendar boundaries.
        A 30-day bill spanning Jan 15 to Feb 13 for 3,000 kWh should produce
        17 days in January (1,700 kWh) and 13 days in February (1,300 kWh).
        """
        utility_csv = """Account_Number,Meter_ID,Billing_Start_Date,Billing_End_Date,Usage_kWh,Total_Charges_USD
ACC-9821,METER-NY-999,2026-01-15,2026-02-13,3000,300.00
"""
        # Save source first to verify database queries
        self.source_util.save()
        records = parse_utility_csv(utility_csv, self.org_a, self.source_util)
        self.assertEqual(len(records), 2)
        
        # Sorted chronologically by start date
        records = sorted(records, key=lambda r: r.start_date)
        
        # Part 1: Jan 15 to Jan 31 (17 days)
        rec1 = records[0]
        self.assertEqual(rec1.facility, self.facility_ny)
        self.assertEqual(rec1.start_date, date(2026, 1, 15))
        self.assertEqual(rec1.end_date, date(2026, 1, 31))
        self.assertEqual(rec1.normalized_value, Decimal('1700.00'))
        # New York grid emissions factor US-NY is 0.23 kg CO2e/kWh. 1700 * 0.23 = 391 kg = 0.391 tonnes CO2e
        self.assertAlmostEqual(float(rec1.calculated_co2e), 0.391, places=3)
        self.assertTrue(any("prorated" in flag.lower() for flag in rec1.validation_flags))

        # Part 2: Feb 1 to Feb 13 (13 days)
        rec2 = records[1]
        self.assertEqual(rec2.facility, self.facility_ny)
        self.assertEqual(rec2.start_date, date(2026, 2, 1))
        self.assertEqual(rec2.end_date, date(2026, 2, 13))
        self.assertEqual(rec2.normalized_value, Decimal('1300.00'))
        # 1300 * 0.23 = 299 kg = 0.299 tonnes CO2e
        self.assertAlmostEqual(float(rec2.calculated_co2e), 0.299, places=3)

    def test_travel_parser_geodesic_math(self):
        """
        Verify geodesic distance calculations using JFK to LHR.
        Also check flight class-of-service scaling (Business > Economy).
        """
        # Spherical distance JFK -> LHR is approx 5540 - 5570 km
        dist = calculate_iata_distance('JFK', 'LHR')
        self.assertTrue(5500 < dist < 5600)
        
        # Test class factor multipliers
        # JFK-LHR is 5562 km.
        # Economy: 0.15 kg CO2e/km -> 5562 * 0.15 = 834.3 kg = 0.834 tonnes
        # Business: 0.29 kg CO2e/km -> 5562 * 0.29 = 1612.98 kg = 1.613 tonnes
        _, _, carbon_eco = compute_travel_emissions('FLIGHT', dist, travel_class='ECONOMY')
        _, _, carbon_bus = compute_travel_emissions('FLIGHT', dist, travel_class='BUSINESS')
        
        self.assertTrue(carbon_bus > carbon_eco * Decimal('1.9')) # Business factor is nearly 2x economy
        
        # Parse realistic CSV containing missing flight distance & hotel stay
        travel_csv = """Booking_ID,Travel_Date,Category,Origin,Destination,Travel_Class,Qty,Duration_Days
TRIP-101,2026-03-01,Flight,JFK,LHR,Business,,
TRIP-102,2026-03-05,Hotel,,,Standard,,4
"""
        records = parse_travel_csv(travel_csv, self.org_a, self.source_travel)
        self.assertEqual(len(records), 2)
        
        rec1 = records[0]
        self.assertEqual(rec1.scope, 'SCOPE_3')
        self.assertTrue(rec1.category.startswith('Business Travel - Flight'))
        self.assertTrue(5500 < rec1.normalized_value < 5600)
        self.assertEqual(rec1.normalized_unit, 'KM')
        self.assertEqual(rec1.status, 'SUSPICIOUS') # marked suspicious because distance fell back to coordinates
        self.assertTrue(any("geodesically" in flag.lower() for flag in rec1.validation_flags))

        rec2 = records[1]
        self.assertEqual(rec2.scope, 'SCOPE_3')
        self.assertEqual(rec2.category, 'Business Travel - Hotel Stay')
        self.assertEqual(rec2.normalized_value, Decimal('4'))
        self.assertEqual(rec2.normalized_unit, 'NIGHTS')
        # 4 nights * 20.5 kg/night = 82 kg = 0.082 tonnes CO2e
        self.assertAlmostEqual(float(rec2.calculated_co2e), 0.082, places=3)
