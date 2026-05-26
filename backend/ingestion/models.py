from django.db import models
from django.contrib.auth.models import User

class Organization(models.Model):
    """
    Represents an enterprise client. Used to enforce multi-tenancy.
    All data rows, facilities, and sources are partition-locked by this model.
    """
    name = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Facility(models.Model):
    """
    Represents a physical asset or facility of an Organization.
    Used to resolve plant codes (e.g. SAP 'Werk' DE01) or utility meter numbers.
    Each facility has a region which maps to specific electricity grid carbon factors.
    """
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='facilities')
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=100, help_text="Plant code (e.g., DE01, US02) or Meter ID")
    region = models.CharField(max_length=100, help_text="e.g. DE (Germany), US-NY (New York), US-CA (California) for Scope 2 grid emission factor lookup")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('organization', 'code')
        verbose_name_plural = "Facilities"

    def __str__(self):
        return f"{self.name} ({self.code})"


class IngestionSource(models.Model):
    """
    Tracks the source of truth for ingested data batches (files uploaded or API feeds).
    """
    SOURCE_TYPES = [
        ('SAP', 'SAP ERP Fuel & Procurement'),
        ('UTILITY', 'Utility Portal Export'),
        ('TRAVEL', 'Corporate Travel Platform'),
    ]

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='ingestion_sources')
    source_type = models.CharField(max_length=20, choices=SOURCE_TYPES)
    filename = models.CharField(max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    def __str__(self):
        return f"{self.source_type} Import: {self.filename} ({self.uploaded_at.strftime('%Y-%m-%d %H:%M')})"


class NormalizedEmissionRecord(models.Model):
    """
    The central, audit-ready data model. Stores normalized, standardized data 
    and the calculated carbon emissions (in metric tonnes of CO2e).
    """
    STATUS_CHOICES = [
        ('PENDING_REVIEW', 'Pending Review'),
        ('SUSPICIOUS', 'Flagged as Suspicious'),
        ('APPROVED', 'Approved'),
        ('LOCKED', 'Locked for Audit'),
    ]

    SCOPE_CHOICES = [
        ('SCOPE_1', 'Scope 1 (Direct)'),
        ('SCOPE_2', 'Scope 2 (Indirect - purchased electricity/heat)'),
        ('SCOPE_3', 'Scope 3 (Other indirect - value chain / travel)'),
    ]

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='emission_records')
    facility = models.ForeignKey(Facility, on_delete=models.SET_NULL, null=True, blank=True, related_name='emission_records')
    source = models.ForeignKey(IngestionSource, on_delete=models.CASCADE, related_name='emission_records')
    
    source_type = models.CharField(max_length=20, choices=IngestionSource.SOURCE_TYPES)
    scope = models.CharField(max_length=15, choices=SCOPE_CHOICES)
    category = models.CharField(max_length=100, help_text="e.g. Diesel Combustion, Grid Electricity, Business Travel - Flights")
    
    # original source data fields for reference and audit trail
    original_value = models.DecimalField(max_digits=18, decimal_places=4)
    original_unit = models.CharField(max_length=50)
    
    # Normalized fields (standardized to Liters, kWh, Passenger-Kilometers, etc.)
    normalized_value = models.DecimalField(max_digits=18, decimal_places=4)
    normalized_unit = models.CharField(max_length=50)
    
    # Computed emissions (always in Metric Tonnes of CO2e)
    calculated_co2e = models.DecimalField(max_digits=18, decimal_places=6)
    
    # Time boundaries of activity
    start_date = models.DateField()
    end_date = models.DateField()
    
    # Review & Audit readiness state
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING_REVIEW')
    validation_flags = models.JSONField(default=list, blank=True, help_text="List of warnings/anomalies (e.g. spikes, units)")
    raw_payload = models.JSONField(help_text="Full dictionary of the original raw record as ingested")
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-start_date', '-created_at']

    def __str__(self):
        return f"{self.scope} | {self.category} | {self.calculated_co2e} tCO2e | Status: {self.status}"


class AuditLogEntry(models.Model):
    """
    Strict historical ledger documenting manual overrides, edits, and state transitions.
    """
    record = models.ForeignKey(NormalizedEmissionRecord, on_delete=models.CASCADE, related_name='audit_logs')
    changed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)
    action = models.CharField(max_length=50, help_text="e.g., CREATE, EDIT, APPROVE, LOCK")
    changes = models.JSONField(default=dict, blank=True, help_text="Key-value mapping of fields changed (e.g., {'original_value': [100.0, 120.0]})")
    justification = models.TextField(help_text="Mandatory textual explanation provided by the analyst for manual changes")

    class Meta:
        ordering = ['-changed_at']

    def __str__(self):
        return f"{self.action} on Record #{self.record.id} by {self.changed_by.username if self.changed_by else 'System'} at {self.changed_at.strftime('%Y-%m-%d %H:%M')}"
