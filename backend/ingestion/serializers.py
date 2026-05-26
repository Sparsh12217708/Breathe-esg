from rest_framework import serializers
from django.contrib.auth.models import User
from ingestion.models import Organization, Facility, IngestionSource, NormalizedEmissionRecord, AuditLogEntry

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'email']


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ['id', 'name', 'created_at']


class FacilitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Facility
        fields = ['id', 'organization', 'name', 'code', 'region', 'created_at']


class IngestionSourceSerializer(serializers.ModelSerializer):
    uploaded_by_detail = UserSerializer(source='uploaded_by', read_only=True)
    
    class Meta:
        model = IngestionSource
        fields = ['id', 'organization', 'source_type', 'filename', 'uploaded_at', 'uploaded_by', 'uploaded_by_detail']


class AuditLogEntrySerializer(serializers.ModelSerializer):
    changed_by_detail = UserSerializer(source='changed_by', read_only=True)

    class Meta:
        model = AuditLogEntry
        fields = ['id', 'record', 'changed_by', 'changed_by_detail', 'changed_at', 'action', 'changes', 'justification']


class NormalizedEmissionRecordSerializer(serializers.ModelSerializer):
    facility_detail = FacilitySerializer(source='facility', read_only=True)
    source_detail = IngestionSourceSerializer(source='source', read_only=True)
    audit_logs = AuditLogEntrySerializer(many=True, read_only=True)

    class Meta:
        model = NormalizedEmissionRecord
        fields = [
            'id', 'organization', 'facility', 'facility_detail', 'source', 'source_detail',
            'source_type', 'scope', 'category', 'original_value', 'original_unit',
            'normalized_value', 'normalized_unit', 'calculated_co2e', 'start_date', 'end_date',
            'status', 'validation_flags', 'raw_payload', 'created_at', 'updated_at', 'audit_logs'
        ]
        read_only_fields = ['normalized_value', 'normalized_unit', 'calculated_co2e', 'validation_flags', 'raw_payload', 'created_at', 'updated_at']
