import csv
import io
from decimal import Decimal
from datetime import date, datetime
from django.db import transaction
from django.db.models import Sum, Count
from django.db.models.functions import TruncMonth
from django.contrib.auth.models import User
from rest_framework import viewsets, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError

from ingestion.models import Organization, Facility, IngestionSource, NormalizedEmissionRecord, AuditLogEntry
from ingestion.serializers import NormalizedEmissionRecordSerializer, IngestionSourceSerializer, AuditLogEntrySerializer
from ingestion.parsers.sap_parser import parse_sap_csv
from ingestion.parsers.utility_parser import parse_utility_csv
from ingestion.parsers.travel_parser import parse_travel_csv
from ingestion.parsers.carbon_calculator import (
    normalize_value,
    compute_fuel_emissions,
    compute_electricity_emissions,
    compute_travel_emissions
)

class RecordViewSet(viewsets.ModelViewSet):
    """
    Unified viewport for managing normalized emission rows.
    Implements multi-tenancy filters, locked-row guards, mandatory edit justifications,
    and automatic carbon re-computations upon correction.
    """
    serializer_class = NormalizedEmissionRecordSerializer

    def get_queryset(self):
        # Enforce multi-tenancy based on query parameter organization
        org_id = self.request.query_params.get('organization_id')
        if not org_id:
            # Fallback to the first organization for demonstration convenience
            first_org = Organization.objects.first()
            org_id = first_org.id if first_org else None
            
        if not org_id:
            return NormalizedEmissionRecord.objects.none()
            
        queryset = NormalizedEmissionRecord.objects.filter(organization_id=org_id)
        
        # Apply filters
        status_param = self.request.query_params.get('status')
        source_type = self.request.query_params.get('source_type')
        scope = self.request.query_params.get('scope')
        
        if status_param:
            queryset = queryset.filter(status=status_param)
        if source_type:
            queryset = queryset.filter(source_type=source_type)
        if scope:
            queryset = queryset.filter(scope=scope)
            
        return queryset

    @transaction.atomic
    def perform_update(self, serializer):
        record = self.get_object()
        
        # 1. Lock Check
        if record.status == 'LOCKED':
            raise ValidationError("This record has been locked for audit and cannot be modified.")

        # 2. Justification Check
        justification = self.request.data.get('justification')
        if not justification or not justification.strip():
            raise ValidationError("A written justification is mandatory for auditing all manual corrections.")

        # 3. Calculate dynamic carbon recalculations
        original_qty = record.original_value
        new_qty_str = self.request.data.get('original_value')
        
        # Determine current fields in request or fallback to existing
        original_unit = self.request.data.get('original_unit', record.original_unit)
        
        # Capture historic values for Audit Log
        changes = {}
        
        if new_qty_str is not None:
            new_qty = Decimal(str(new_qty_str))
            if new_qty != original_qty:
                changes['original_value'] = [float(original_qty), float(new_qty)]
                
                # Perform recalculation!
                norm_val, norm_unit = normalize_value(new_qty, original_unit)
                
                # Dynamic recalculation depending on source type
                if record.source_type == 'SAP':
                    mat_code = record.raw_payload.get('material_code', 'DIESEL')
                    scope, category, carbon_t = compute_fuel_emissions(mat_code, norm_val, norm_unit)
                elif record.source_type == 'UTILITY':
                    region = record.facility.region if record.facility else 'DEFAULT'
                    scope = 'SCOPE_2'
                    category = record.category
                    carbon_t = compute_electricity_emissions(norm_val, region)
                else:  # TRAVEL
                    transport_type = record.raw_payload.get('transport_type', 'FLIGHT')
                    travel_class = record.raw_payload.get('travel_class', 'ECONOMY')
                    nights = int(record.raw_payload.get('nights', 1))
                    
                    if 'FLIGHT' in transport_type.upper():
                        scope, category, carbon_t = compute_travel_emissions('FLIGHT', norm_val, travel_class=travel_class)
                    elif 'HOTEL' in transport_type.upper():
                        scope, category, carbon_t = compute_travel_emissions('HOTEL', distance_km=0, nights=int(norm_val))
                    else:
                        scope, category, carbon_t = compute_travel_emissions(transport_type, norm_val)
                
                # Save changes
                changes['calculated_co2e'] = [float(record.calculated_co2e), float(carbon_t)]
                
                serializer.save(
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    calculated_co2e=carbon_t,
                    status='PENDING_REVIEW' # Reset status on manual change
                )
            else:
                serializer.save()
        else:
            serializer.save()

        # Update remaining fields if changes
        updated_record = self.get_object()
        
        # Default user or standard session user
        user = self.request.user if self.request.user.is_authenticated else User.objects.first()
        
        # Write to audit ledger
        AuditLogEntry.objects.create(
            record=updated_record,
            changed_by=user,
            action='EDIT',
            changes=changes,
            justification=justification
        )

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        """Approve record state."""
        record = self.get_object()
        if record.status == 'LOCKED':
            return Response({"error": "Cannot approve a locked record."}, status=status.HTTP_400_BAD_REQUEST)
            
        record.status = 'APPROVED'
        # Clear specific warning flags if approved
        record.save()
        
        user = request.user if request.user.is_authenticated else User.objects.first()
        justification = request.data.get('justification', 'Analyst review completed, record approved.')
        
        AuditLogEntry.objects.create(
            record=record,
            changed_by=user,
            action='APPROVE',
            changes={"status": [record.status, 'APPROVED']},
            justification=justification
        )
        
        return Response(NormalizedEmissionRecordSerializer(record).data)

    @action(detail=True, methods=['post'])
    def lock(self, request, pk=None):
        """Lock record for final audit submission."""
        record = self.get_object()
        record.status = 'LOCKED'
        record.save()
        
        user = request.user if request.user.is_authenticated else User.objects.first()
        justification = request.data.get('justification', 'Final sign-off, record locked for auditors.')
        
        AuditLogEntry.objects.create(
            record=record,
            changed_by=user,
            action='LOCK',
            changes={"status": [record.status, 'LOCKED']},
            justification=justification
        )
        
        return Response(NormalizedEmissionRecordSerializer(record).data)


class IngestionUploadView(APIView):
    """
    Receives CSV file uploads representing either SAP, UTILITY, or TRAVEL.
    Parses them, maps facility structures, computes carbon, and reports results.
    """
    def post(self, request, format=None):
        source_type = request.data.get('source_type')
        org_id = request.data.get('organization_id')
        uploaded_file = request.FILES.get('file')

        if not source_type or not uploaded_file:
            return Response({"error": "Fields 'source_type' and 'file' are mandatory."}, status=status.HTTP_400_BAD_REQUEST)

        # Enforce multi-tenancy
        org = None
        if org_id:
            org = Organization.objects.filter(id=org_id).first()
        if not org:
            org = Organization.objects.first()
            if not org:
                org = Organization.objects.create(name="Acme Enterprise")

        # Mock logged-in user
        user = request.user if request.user.is_authenticated else User.objects.first()
        if not user:
            user = User.objects.create_superuser(username="admin", password="password")

        # Read content
        try:
            csv_content = uploaded_file.read().decode('utf-8-sig')
        except Exception as e:
            return Response({"error": f"Failed to read file encoding: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)

        # Save Ingestion Source
        ingestion_source = IngestionSource.objects.create(
            organization=org,
            source_type=source_type,
            filename=uploaded_file.name,
            uploaded_by=user
        )

        try:
            # Parse based on type
            if source_type == 'SAP':
                records = parse_sap_csv(csv_content, org, ingestion_source)
            elif source_type == 'UTILITY':
                records = parse_utility_csv(csv_content, org, ingestion_source)
            elif source_type == 'TRAVEL':
                records = parse_travel_csv(csv_content, org, ingestion_source)
            else:
                return Response({"error": f"Unsupported source type: '{source_type}'"}, status=status.HTTP_400_BAD_REQUEST)

            # Bulk save
            with transaction.atomic():
                for record in records:
                    record.save()
                    # Log initial creation audit trail
                    AuditLogEntry.objects.create(
                        record=record,
                        changed_by=user,
                        action='INGEST',
                        justification=f"Row dynamically ingested from {uploaded_file.name}."
                    )

            # Summarize Ingestion Results
            total_rows = len(records)
            suspicious_rows = sum(1 for r in records if r.status == 'SUSPICIOUS')
            total_co2e = sum(r.calculated_co2e for r in records)

            return Response({
                "message": "Ingestion completed successfully.",
                "source_id": ingestion_source.id,
                "filename": uploaded_file.name,
                "total_rows": total_rows,
                "suspicious_rows": suspicious_rows,
                "total_co2e_tonnes": float(total_co2e),
            }, status=status.HTTP_201_CREATED)

        except Exception as e:
            # Clean up IngestionSource on crash
            ingestion_source.delete()
            return Response({"error": f"Ingestion pipeline crash: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class DashboardMetricsView(APIView):
    """
    Calculates carbon totals, status counts, monthly trends, and data validation logs.
    """
    def get(self, request, format=None):
        org_id = request.query_params.get('organization_id')
        if not org_id:
            first_org = Organization.objects.first()
            org_id = first_org.id if first_org else None
            
        if not org_id:
            return Response({"error": "No organization found. Please seed the database first."}, status=status.HTTP_400_BAD_REQUEST)

        records = NormalizedEmissionRecord.objects.filter(organization_id=org_id)

        # 1. Carbon totals by Scope
        scope_sums = records.values('scope').annotate(total_co2e=Sum('calculated_co2e'))
        scope_metrics = {
            'SCOPE_1': 0.0,
            'SCOPE_2': 0.0,
            'SCOPE_3': 0.0
        }
        for item in scope_sums:
            scope_metrics[item['scope']] = float(item['total_co2e'] or 0.0)

        # 2. Count by status
        status_counts = records.values('status').annotate(count=Count('id'))
        status_metrics = {
            'PENDING_REVIEW': 0,
            'SUSPICIOUS': 0,
            'APPROVED': 0,
            'LOCKED': 0
        }
        for item in status_counts:
            status_metrics[item['status']] = item['count']

        # 3. Monthly aggregated trend
        # Standardize dates, grouping by month
        monthly_data = records.annotate(month=TruncMonth('start_date')).values('month').annotate(total_co2e=Sum('calculated_co2e')).order_index_by = ['month']
        
        trend = []
        for item in monthly_data:
            if item['month']:
                trend.append({
                    "month": item['month'].strftime('%Y-%m'),
                    "co2e": float(item['total_co2e'] or 0.0)
                })
        
        # Sort trend chronologically
        trend = sorted(trend, key=lambda x: x['month'])

        # 4. Ingestion file sources summary
        sources_summary = IngestionSource.objects.filter(organization_id=org_id).values('source_type').annotate(count=Count('id'))
        sources_metrics = {}
        for item in sources_summary:
            sources_metrics[item['source_type']] = item['count']

        # 5. Suspicious validation flags breakdown
        suspicious_records = records.filter(status='SUSPICIOUS')[:10]
        recent_flags = []
        for r in suspicious_records:
            recent_flags.append({
                "record_id": r.id,
                "category": r.category,
                "source_type": r.source_type,
                "flags": r.validation_flags,
                "value": float(r.original_value),
                "unit": r.original_unit
            })

        return Response({
            "carbon_totals_tco2e": scope_metrics,
            "status_counts": status_metrics,
            "monthly_trend": trend,
            "source_type_counts": sources_metrics,
            "recent_alerts": recent_flags,
            "total_records_count": records.count()
        })


class SeedDatabaseView(APIView):
    """
    Clears standard records and seeds a highly realistic database structure.
    Preloads a multi-tenant client (Acme Enterprise), factory facilities mapping,
    and a historical log of dirty files containing realistic validation warnings.
    """
    @transaction.atomic
    def post(self, request, format=None):
        # Clean existing database
        NormalizedEmissionRecord.objects.all().delete()
        Facility.objects.all().delete()
        IngestionSource.objects.all().delete()
        Organization.objects.all().delete()
        AuditLogEntry.objects.all().delete()

        # 1. Create Organization
        org = Organization.objects.create(name="Acme Enterprise Ltd")
        
        # 2. Create standard facilities mapping (plant codes and meter ids)
        fac_de = Facility.objects.create(
            organization=org,
            name="Stuttgart Production Plant",
            code="DE01",
            region="DE"
        )
        fac_ny = Facility.objects.create(
            organization=org,
            name="Manhattan Headquarters",
            code="METER-NY-887",
            region="US-NY"
        )
        fac_ca = Facility.objects.create(
            organization=org,
            name="Silicon Valley Lab",
            code="METER-CA-551",
            region="US-CA"
        )

        # Ensure a superuser / test user is available
        user = User.objects.filter(is_superuser=True).first()
        if not user:
            user = User.objects.create_superuser(username="sustainability_analyst", email="analyst@acme.com", password="password")

        # 3. Create mock Ingestion Sources
        source_sap = IngestionSource.objects.create(
            organization=org, source_type='SAP', filename='sap_q1_raw_alv.csv', uploaded_by=user
        )
        source_util = IngestionSource.objects.create(
            organization=org, source_type='UTILITY', filename='utility_coned_jan_march.csv', uploaded_by=user
        )
        source_travel = IngestionSource.objects.create(
            organization=org, source_type='TRAVEL', filename='navan_corporate_flights.csv', uploaded_by=user
        )

        # 4. Insert Mock Normalized SAP Records (German export raw rows)
        sap_records = [
            # Scope 1 Clean Diesel
            NormalizedEmissionRecord(
                organization=org, facility=fac_de, source=source_sap, source_type='SAP',
                scope='SCOPE_1', category='Stationary Combustion - Diesel',
                original_value=Decimal('4200.0'), original_unit='L',
                normalized_value=Decimal('4200.0'), normalized_unit='L',
                calculated_co2e=Decimal('11.256'), # 4200 * 2.68 / 1000
                start_date=date(2026, 1, 10), end_date=date(2026, 1, 10),
                status='APPROVED', validation_flags=[],
                raw_payload={"buchungsdatum": "10.01.2026", "werk": "DE01", "materialnummer": "FUEL_DIESEL", "menge": "4200", "me": "L"}
            ),
            # Scope 3 Procurement Steel (German header parsing)
            NormalizedEmissionRecord(
                organization=org, facility=fac_de, source=source_sap, source_type='SAP',
                scope='SCOPE_3', category='Purchased Goods and Services - Steel',
                original_value=Decimal('15.5'), original_unit='TO', # Tonnes
                normalized_value=Decimal('15500.0'), normalized_unit='KG',
                calculated_co2e=Decimal('28.675'), # 15500 * 1.85 / 1000
                start_date=date(2026, 2, 14), end_date=date(2026, 2, 14),
                status='PENDING_REVIEW', validation_flags=[],
                raw_payload={"buchungsdatum": "14.02.2026", "werk": "DE01", "materialnummer": "PROCURE_STEEL", "menge": "15,5", "me": "TO"}
            ),
            # Suspicious SAP row (Massive volume spike warning)
            NormalizedEmissionRecord(
                organization=org, facility=fac_de, source=source_sap, source_type='SAP',
                scope='SCOPE_1', category='Stationary Combustion - Diesel',
                original_value=Decimal('995200.0'), original_unit='L',
                normalized_value=Decimal('995200.0'), normalized_unit='L',
                calculated_co2e=Decimal('2667.136'),
                start_date=date(2026, 3, 20), end_date=date(2026, 3, 20),
                status='SUSPICIOUS', validation_flags=["Extremely high transactional quantity (> 500,000). Verify decimal places."],
                raw_payload={"buchungsdatum": "20.03.2026", "werk": "DE01", "materialnummer": "FUEL_DIESEL", "menge": "995200", "me": "L"}
            )
        ]

        # 5. Insert Mock Normalized Utility Records (overlapping billing calendar months)
        utility_records = [
            # NYC HQ Electricity - Jan 15 to Feb 14 split
            # Jan split (17 days) -> 1700 kWh -> 1700 * 0.23 / 1000 = 0.391 tonnes
            NormalizedEmissionRecord(
                organization=org, facility=fac_ny, source=source_util, source_type='UTILITY',
                scope='SCOPE_2', category='Purchased Electricity - Grid Grid-mix',
                original_value=Decimal('1700.0'), original_unit='kWh',
                normalized_value=Decimal('1700.0'), normalized_unit='kWh',
                calculated_co2e=Decimal('0.391'),
                start_date=date(2026, 1, 15), end_date=date(2026, 1, 31),
                status='APPROVED', validation_flags=["Billing record dynamically prorated. Allocating 17/30 days to January 2026."],
                raw_payload={"account_number": "ACC-881", "meter_number": "METER-NY-887", "billing_start_date": "2026-01-15", "billing_end_date": "2026-02-14", "usage_kwh": "3000"}
            ),
            # Feb split (13 days) -> 1300 kWh -> 1300 * 0.23 / 1000 = 0.299 tonnes
            NormalizedEmissionRecord(
                organization=org, facility=fac_ny, source=source_util, source_type='UTILITY',
                scope='SCOPE_2', category='Purchased Electricity - Grid Grid-mix',
                original_value=Decimal('1300.0'), original_unit='kWh',
                normalized_value=Decimal('1300.0'), normalized_unit='kWh',
                calculated_co2e=Decimal('0.299'),
                start_date=date(2026, 2, 1), end_date=date(2026, 2, 14),
                status='PENDING_REVIEW', validation_flags=["Billing record dynamically prorated. Allocating 13/30 days to February 2026."],
                raw_payload={"account_number": "ACC-881", "meter_number": "METER-NY-887", "billing_start_date": "2026-01-15", "billing_end_date": "2026-02-14", "usage_kwh": "3000"}
            ),
            # Silicon Valley Electricity - California Regional Factor
            NormalizedEmissionRecord(
                organization=org, facility=fac_ca, source=source_util, source_type='UTILITY',
                scope='SCOPE_2', category='Purchased Electricity - Grid Grid-mix',
                original_value=Decimal('4000.0'), original_unit='kWh',
                normalized_value=Decimal('4000.0'), normalized_unit='kWh',
                calculated_co2e=Decimal('0.72'), # 4000 * 0.18 / 1000
                start_date=date(2026, 2, 1), end_date=date(2026, 2, 28),
                status='APPROVED', validation_flags=[],
                raw_payload={"account_number": "ACC-552", "meter_number": "METER-CA-551", "billing_start_date": "2026-02-01", "billing_end_date": "2026-02-28", "usage_kwh": "4000"}
            ),
            # Suspicious Zero Usage Bill
            NormalizedEmissionRecord(
                organization=org, facility=fac_ny, source=source_util, source_type='UTILITY',
                scope='SCOPE_2', category='Purchased Electricity - Grid Grid-mix',
                original_value=Decimal('0.0'), original_unit='kWh',
                normalized_value=Decimal('0.0'), normalized_unit='kWh',
                calculated_co2e=Decimal('0.0'),
                start_date=date(2026, 3, 1), end_date=date(2026, 3, 31),
                status='SUSPICIOUS', validation_flags=["Zero usage reported with non-zero financial billing charges."],
                raw_payload={"account_number": "ACC-881", "meter_number": "METER-NY-887", "billing_start_date": "2026-03-01", "billing_end_date": "2026-03-31", "usage_kwh": "0", "total_charges_usd": "180.00"}
            )
        ]

        # 6. Insert Mock Normalized Travel Records (great-circle calculations & hotel nights)
        travel_records = [
            # Clean Flight JFK to SFO Economy
            # geodesic JFK -> SFO is 4150 km. 4150 * 0.15 / 1000 = 0.62 tonnes
            NormalizedEmissionRecord(
                organization=org, facility=None, source=source_travel, source_type='TRAVEL',
                scope='SCOPE_3', category='Business Travel - Flight (ECONOMY)',
                original_value=Decimal('4152.0'), original_unit='KM',
                normalized_value=Decimal('4152.0'), normalized_unit='KM',
                calculated_co2e=Decimal('0.6228'),
                start_date=date(2026, 1, 15), end_date=date(2026, 1, 15),
                status='APPROVED', validation_flags=[],
                raw_payload={"trip_id": "TRIP-801", "date": "2026-01-15", "transport_type": "Flight", "origin": "JFK", "destination": "SFO", "travel_class": "Economy"}
            ),
            # Flight JFK to LHR Business - Missing distance fallback warning
            NormalizedEmissionRecord(
                organization=org, facility=None, source=source_travel, source_type='TRAVEL',
                scope='SCOPE_3', category='Business Travel - Flight (BUSINESS)',
                original_value=Decimal('5562.0'), original_unit='KM',
                normalized_value=Decimal('5562.0'), normalized_unit='KM',
                calculated_co2e=Decimal('1.61298'), # 5562 * 0.29 / 1000
                start_date=date(2026, 2, 10), end_date=date(2026, 2, 10),
                status='SUSPICIOUS', validation_flags=["Missing distance. Geodesically calculated great-circle distance between JFK and LHR (5562.0 km)."],
                raw_payload={"trip_id": "TRIP-802", "date": "2026-02-10", "transport_type": "Flight", "origin": "JFK", "destination": "LHR", "travel_class": "Business"}
            ),
            # Hotel stay (4 nights)
            NormalizedEmissionRecord(
                organization=org, facility=None, source=source_travel, source_type='TRAVEL',
                scope='SCOPE_3', category='Business Travel - Hotel Stay',
                original_value=Decimal('4.0'), original_unit='NIGHTS',
                normalized_value=Decimal('4.0'), normalized_unit='NIGHTS',
                calculated_co2e=Decimal('0.082'), # 4 * 20.5 / 1000
                start_date=date(2026, 2, 12), end_date=date(2026, 2, 16),
                status='APPROVED', validation_flags=[],
                raw_payload={"trip_id": "TRIP-802", "date": "2026-02-12", "transport_type": "Hotel", "nights": "4"}
            )
        ]

        # Save all records
        all_records = sap_records + utility_records + travel_records
        for r in all_records:
            r.save()
            AuditLogEntry.objects.create(
                record=r,
                changed_by=user,
                action='INGEST',
                justification="Mock data seeded for demonstration board."
            )

        return Response({
            "message": "Database successfully cleared and seeded with Acme Enterprise corporate data.",
            "organization_id": org.id,
            "organization_name": org.name,
            "records_seeded": len(all_records),
            "facilities_seeded": 3
        }, status=status.HTTP_200_OK)
