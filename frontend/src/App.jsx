import React, { useState, useEffect } from 'react';
import { 
  Upload, CheckCircle, Lock, AlertTriangle, TrendingUp, Plus, 
  Activity, FileText, RefreshCw, Search, Filter, Calendar, 
  DollarSign, MapPin, User, Edit, Clock, Info, ShieldAlert, Check
} from 'lucide-react';

const API_BASE = 'http://127.0.0.1:8000/api';

export default function App() {
  const [records, setRecords] = useState([]);
  const [metrics, setMetrics] = useState({
    carbon_totals_tco2e: { SCOPE_1: 0, SCOPE_2: 0, SCOPE_3: 0 },
    status_counts: { PENDING_REVIEW: 0, SUSPICIOUS: 0, APPROVED: 0, LOCKED: 0 },
    monthly_trend: [],
    source_type_counts: {},
    recent_alerts: [],
    total_records_count: 0
  });
  
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [activeSourceType, setActiveSourceType] = useState('SAP'); // SAP, UTILITY, TRAVEL
  const [selectedRecord, setSelectedRecord] = useState(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [isAuditModalOpen, setIsAuditModalOpen] = useState(false);
  
  // Edit Form Fields
  const [editValue, setEditValue] = useState('');
  const [editUnit, setEditUnit] = useState('');
  const [editJustification, setEditJustification] = useState('');
  
  // Notification Toast
  const [notification, setNotification] = useState(null);
  
  // Filters
  const [filters, setFilters] = useState({
    scope: '',
    status: '',
    source_type: '',
    search: ''
  });

  const showNotification = (message, type = 'success') => {
    setNotification({ message, type });
    setTimeout(() => setNotification(null), 5000);
  };

  const fetchRecords = async () => {
    setLoading(true);
    try {
      const queryParams = new URLSearchParams();
      if (filters.scope) queryParams.append('scope', filters.scope);
      if (filters.status) queryParams.append('status', filters.status);
      if (filters.source_type) queryParams.append('source_type', filters.source_type);
      
      const response = await fetch(`${API_BASE}/records/?${queryParams.toString()}`);
      if (response.ok) {
        const data = await response.json();
        // Client side simple fuzzy filter for search
        if (filters.search) {
          const s = filters.search.toLowerCase();
          const filtered = data.filter(r => 
            r.category.toLowerCase().includes(s) || 
            (r.facility_detail && r.facility_detail.name.toLowerCase().includes(s)) ||
            r.original_unit.toLowerCase().includes(s)
          );
          setRecords(filtered);
        } else {
          setRecords(data);
        }
      }
    } catch (e) {
      showNotification('Failed to connect to backend REST API.', 'error');
    } finally {
      setLoading(false);
    }
  };

  const fetchMetrics = async () => {
    try {
      const response = await fetch(`${API_BASE}/metrics/`);
      if (response.ok) {
        const data = await response.json();
        setMetrics(data);
      }
    } catch (e) {
      console.error(e);
    }
  };

  const initData = () => {
    fetchRecords();
    fetchMetrics();
  };

  useEffect(() => {
    initData();
  }, [filters.scope, filters.status, filters.source_type, filters.search]);

  // Seeding Database
  const handleSeedData = async () => {
    setLoading(true);
    try {
      const response = await fetch(`${API_BASE}/seed/`, { method: 'POST' });
      if (response.ok) {
        const data = await response.json();
        showNotification(data.message, 'success');
        initData();
      } else {
        showNotification('Failed to seed database.', 'error');
      }
    } catch (e) {
      showNotification('Seeding error: server offline.', 'error');
    } finally {
      setLoading(false);
    }
  };

  // Uploading raw files
  const handleFileUpload = async (event) => {
    const file = event.target.files[0];
    if (!file) return;

    const formData = new FormData();
    formData.append('file', file);
    formData.append('source_type', activeSourceType);

    setUploading(true);
    try {
      const response = await fetch(`${API_BASE}/ingest/upload/`, {
        method: 'POST',
        body: formData
      });

      if (response.ok) {
        const result = await response.json();
        showNotification(
          `Ingested ${result.total_rows} rows from ${result.filename}. Added ${result.total_co2e_tonnes.toFixed(2)} tCO2e. Mapped ${result.suspicious_rows} suspicious flags.`,
          'success'
        );
        initData();
      } else {
        const err = await response.json();
        showNotification(`Ingestion failed: ${err.error || 'Server error'}`, 'error');
      }
    } catch (e) {
      showNotification('Connection failure during file upload.', 'error');
    } finally {
      setUploading(false);
      // Reset input element
      event.target.value = '';
    }
  };

  // Record action: Approve
  const handleApproveRecord = async (record) => {
    try {
      const response = await fetch(`${API_BASE}/records/${record.id}/approve/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ justification: 'Sustainability analyst sign-off verified.' })
      });
      if (response.ok) {
        showNotification(`Record #${record.id} signed off successfully.`, 'success');
        initData();
      }
    } catch (e) {
      showNotification('Approval transaction failed.', 'error');
    }
  };

  // Record action: Lock for Audit
  const handleLockRecord = async (record) => {
    try {
      const response = await fetch(`${API_BASE}/records/${record.id}/lock/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ justification: 'Row finalized and locked for third-party auditing.' })
      });
      if (response.ok) {
        showNotification(`Record #${record.id} permanently locked for audit.`, 'success');
        initData();
      }
    } catch (e) {
      showNotification('Audit locking failed.', 'error');
    }
  };

  // Open Edit Panel
  const openEditModal = (record) => {
    setSelectedRecord(record);
    setEditValue(record.original_value);
    setEditUnit(record.original_unit);
    setEditJustification('');
    setIsEditModalOpen(true);
  };

  // Submit edits
  const handleUpdateSubmit = async () => {
    if (!editJustification.trim()) {
      showNotification('Auditable justification is mandatory to save manual overrides.', 'error');
      return;
    }

    try {
      const response = await fetch(`${API_BASE}/records/${selectedRecord.id}/`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          original_value: editValue,
          original_unit: editUnit,
          justification: editJustification
        })
      });

      if (response.ok) {
        showNotification(`Record #${selectedRecord.id} dynamically recalculated and saved.`, 'success');
        setIsEditModalOpen(false);
        initData();
      } else {
        const err = await response.json();
        showNotification(`Update rejected: ${err[0] || 'Check values'}`, 'error');
      }
    } catch (e) {
      showNotification('Server connection failure on manual correction.', 'error');
    }
  };

  // Open History modal
  const openAuditModal = (record) => {
    setSelectedRecord(record);
    setIsAuditModalOpen(true);
  };

  // Helper for active source details
  const getSourceDetails = () => {
    switch (activeSourceType) {
      case 'SAP':
        return {
          title: 'SAP ERP Fuel & Procurement',
          desc: 'Processes standard ALV reports. Detects German headers (Buchungsdatum, Werk, Menge), resolves plants, and parses European date/number masks.',
          accept: '.csv'
        };
      case 'UTILITY':
        return {
          title: 'Utility Portal Electricity',
          desc: 'Processes CSV portal billing cycles. Prorates overlapping dates into daily averages, allocations by calendar month, and maps grid factors.',
          accept: '.csv'
        };
      case 'TRAVEL':
        return {
          title: 'Corporate Travel platform',
          desc: 'Ingests flight, rail, and hotel reports. Computes geodesic distance fallback from airport codes (IATA) and scales flights by seat class.',
          accept: '.csv'
        };
      default:
        return {};
    }
  };

  const activeSource = getSourceDetails();

  // Dynamic CSS Chart Math
  const maxTrendValue = metrics.monthly_trend.length > 0 
    ? Math.max(...metrics.monthly_trend.map(item => item.co2e), 1.0) 
    : 1.0;

  return (
    <div className="app-container">
      {/* Toast Notification */}
      {notification && (
        <div style={{
          position: 'fixed',
          top: '20px',
          right: '20px',
          zIndex: 2000,
          background: notification.type === 'success' ? '#065f46' : '#991b1b',
          color: '#ffffff',
          border: `1px solid ${notification.type === 'success' ? '#10b981' : '#ef4444'}`,
          padding: '1rem 1.5rem',
          borderRadius: '12px',
          boxShadow: '0 10px 25px -5px rgba(0,0,0,0.5)',
          display: 'flex',
          alignItems: 'center',
          gap: '0.75rem',
          fontWeight: 600,
          fontSize: '0.875rem',
          animation: 'fadeIn 0.2s ease-out'
        }}>
          {notification.type === 'success' ? <CheckCircle size={18} /> : <AlertTriangle size={18} />}
          <span>{notification.message}</span>
        </div>
      )}

      {/* Header */}
      <header className="app-header">
        <div className="brand-section">
          <h1>
            <Activity size={28} style={{ color: '#3b82f6' }} />
            Breathe ESG <span style={{ color: 'var(--text-muted)', fontSize: '1rem', fontWeight: 500 }}>Ingest & Review Board</span>
          </h1>
          <p>Real-time enterprise Scope 1, 2, and 3 carbon audit ledgers and dynamic proration engine.</p>
        </div>
        <div className="header-actions">
          <button className="btn btn-secondary" onClick={handleSeedData} disabled={loading}>
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} />
            Seed Demo Corporate Data
          </button>
        </div>
      </header>

      {/* Metrics Ribbon */}
      <section className="metrics-grid">
        <div className="metric-card scope-1">
          <div className="metric-header">
            <span>SCOPE 1 (Direct Fuel)</span>
            <TrendingUp size={18} style={{ color: '#f43f5e' }} />
          </div>
          <div className="metric-value">
            {metrics.carbon_totals_tco2e.SCOPE_1.toFixed(3)}
          </div>
          <div className="metric-unit">Metric Tonnes CO2e</div>
        </div>

        <div className="metric-card scope-2">
          <div className="metric-header">
            <span>SCOPE 2 (Electricity Grid)</span>
            <TrendingUp size={18} style={{ color: '#06b6d4' }} />
          </div>
          <div className="metric-value">
            {metrics.carbon_totals_tco2e.SCOPE_2.toFixed(3)}
          </div>
          <div className="metric-unit">Metric Tonnes CO2e</div>
        </div>

        <div className="metric-card scope-3">
          <div className="metric-header">
            <span>SCOPE 3 (Travel & Value Chain)</span>
            <TrendingUp size={18} style={{ color: '#10b981' }} />
          </div>
          <div className="metric-value">
            {metrics.carbon_totals_tco2e.SCOPE_3.toFixed(3)}
          </div>
          <div className="metric-unit">Metric Tonnes CO2e</div>
        </div>

        <div className="metric-card total">
          <div className="metric-header">
            <span>AUDIT READINESS STATE</span>
            <Lock size={18} style={{ color: '#3b82f6' }} />
          </div>
          <div className="metric-value" style={{ fontSize: '1.75rem', marginTop: '0.25rem' }}>
            {metrics.status_counts.APPROVED + metrics.status_counts.LOCKED} <span style={{ fontSize: '0.875rem', color: 'var(--text-secondary)' }}>/ {metrics.total_records_count} signed</span>
          </div>
          <div className="metric-unit" style={{ marginTop: '0.5rem', display: 'flex', gap: '0.5rem' }}>
            <span className="badge badge-locked">{metrics.status_counts.LOCKED} Locked</span>
            <span className="badge badge-approved">{metrics.status_counts.APPROVED} Approved</span>
          </div>
        </div>
      </section>

      {/* Suspicious Banner alerts */}
      {metrics.status_counts.SUSPICIOUS > 0 && (
        <div className="alerts-banner">
          <div className="alerts-info">
            <ShieldAlert size={20} />
            <span>Review required: {metrics.status_counts.SUSPICIOUS} records flagged with data validations (massive spikes, missing coordinates, daily proration splits).</span>
          </div>
          <span style={{ fontSize: '0.75rem', color: '#f87171', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.5px' }}>
            Action Required Below
          </span>
        </div>
      )}

      {/* Main Layout Split */}
      <div className="main-dashboard-grid">
        
        {/* Left Side: Upload Panel & CSS Trend Chart */}
        <aside style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          
          {/* File Uploading Portal */}
          <div className="upload-panel">
            <h2 className="panel-title">
              <Upload size={18} style={{ color: '#3b82f6' }} />
              Ingest Data Source
            </h2>
            
            <div className="source-selectors">
              <button 
                className={`source-btn ${activeSourceType === 'SAP' ? 'active' : ''}`}
                onClick={() => setActiveSourceType('SAP')}
              >
                <Activity size={16} />
                SAP
              </button>
              <button 
                className={`source-btn ${activeSourceType === 'UTILITY' ? 'active' : ''}`}
                onClick={() => setActiveSourceType('UTILITY')}
              >
                <DollarSign size={16} />
                Utility
              </button>
              <button 
                className={`source-btn ${activeSourceType === 'TRAVEL' ? 'active' : ''}`}
                onClick={() => setActiveSourceType('TRAVEL')}
              >
                <TrendingUp size={16} />
                Travel
              </button>
            </div>

            <div className="source-explanation">
              <strong>{activeSource.title}</strong>
              <p style={{ marginTop: '0.375rem', color: 'var(--text-secondary)' }}>{activeSource.desc}</p>
            </div>

            <label className="dropzone">
              <Upload size={32} />
              <span>{uploading ? 'Processing Data...' : 'Choose File to Upload'}</span>
              <p>Supports {activeSource.accept} raw logs</p>
              <input 
                type="file" 
                className="file-input" 
                accept={activeSource.accept}
                onChange={handleFileUpload}
                disabled={uploading}
              />
            </label>
          </div>

          {/* Monthly dynamic carbon bar chart */}
          <div className="chart-container">
            <h3 className="chart-title">
              <span>Carbon Monthly Trend</span>
              <TrendingUp size={16} style={{ color: '#3b82f6' }} />
            </h3>
            
            {metrics.monthly_trend.length === 0 ? (
              <div style={{ height: '180px', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-muted)', fontSize: '0.825rem' }}>
                No monthly data loaded. Seed data to view trends.
              </div>
            ) : (
              <div className="chart-bars-wrapper">
                {metrics.monthly_trend.map((item, idx) => {
                  const heightPercentage = `${(item.co2e / maxTrendValue) * 100}%`;
                  return (
                    <div className="chart-column" key={idx}>
                      <div 
                        className="chart-bar-fill" 
                        style={{ height: heightPercentage }}
                        data-tooltip={`${item.co2e.toFixed(2)} tCO2e`}
                      />
                      <span className="chart-label">{item.month}</span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        {/* Right Side: Filters and Interactive Table review board */}
        <main style={{ display: 'flex', flexDirection: 'column' }}>
          
          {/* Interactive Filters */}
          <div className="filter-bar">
            <div className="filters-left">
              <select 
                className="filter-select"
                value={filters.scope}
                onChange={(e) => setFilters({ ...filters, scope: e.target.value })}
              >
                <option value="">All Scopes</option>
                <option value="SCOPE_1">Scope 1 (Direct)</option>
                <option value="SCOPE_2">Scope 2 (Grid Electricity)</option>
                <option value="SCOPE_3">Scope 3 (Travel & Services)</option>
              </select>

              <select 
                className="filter-select"
                value={filters.status}
                onChange={(e) => setFilters({ ...filters, status: e.target.value })}
              >
                <option value="">All Statuses</option>
                <option value="PENDING_REVIEW">Pending Review</option>
                <option value="SUSPICIOUS">Suspicious Warning</option>
                <option value="APPROVED">Approved</option>
                <option value="LOCKED">Locked</option>
              </select>

              <select 
                className="filter-select"
                value={filters.source_type}
                onChange={(e) => setFilters({ ...filters, source_type: e.target.value })}
              >
                <option value="">All Sources</option>
                <option value="SAP">SAP ERP</option>
                <option value="UTILITY">Utility Portals</option>
                <option value="TRAVEL">Corporate Travel</option>
              </select>
            </div>

            <div className="search-input-wrapper">
              <Search size={16} className="search-icon" />
              <input 
                type="text" 
                placeholder="Search category or plant..."
                className="search-input"
                value={filters.search}
                onChange={(e) => setFilters({ ...filters, search: e.target.value })}
              />
            </div>
          </div>

          {/* Interactive Review Grid */}
          <div className="table-container">
            {loading ? (
              <div style={{ textAlign: 'center', padding: '4rem 2rem', color: 'var(--text-secondary)' }}>
                <RefreshCw size={32} className="animate-spin" style={{ margin: '0 auto 1rem', display: 'block', color: 'var(--primary)' }} />
                <span>Loading carbon ledger records...</span>
              </div>
            ) : records.length === 0 ? (
              <div className="table-empty">
                <FileText size={48} />
                <h3>No emissions data loaded</h3>
                <p style={{ marginTop: '0.5rem', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
                  Seed the database using the button above or upload CSV reports to get started.
                </p>
              </div>
            ) : (
              <table className="emission-table">
                <thead>
                  <tr>
                    <th>Source</th>
                    <th>Emissions Category</th>
                    <th>Original Quantity</th>
                    <th>Emissions (tCO2e)</th>
                    <th>Activity Dates</th>
                    <th>Status</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {records.map((record) => {
                    const isSuspicious = record.status === 'SUSPICIOUS';
                    const isApproved = record.status === 'APPROVED';
                    const isLocked = record.status === 'LOCKED';
                    
                    let rowClass = '';
                    if (isSuspicious) rowClass = 'row-suspicious';
                    else if (isApproved) rowClass = 'row-approved';
                    else if (isLocked) rowClass = 'row-locked';

                    return (
                      <tr key={record.id} className={rowClass}>
                        {/* Source type tag */}
                        <td>
                          <span className={`source-tag ${record.source_type}`}>
                            {record.source_type === 'SAP' && <Activity size={14} />}
                            {record.source_type === 'UTILITY' && <DollarSign size={14} />}
                            {record.source_type === 'TRAVEL' && <TrendingUp size={14} />}
                            {record.source_type}
                          </span>
                          <div className="cell-muted" style={{ fontSize: '0.675rem' }}>
                            File: {record.source_detail?.filename || 'Seeded Raw'}
                          </div>
                        </td>

                        {/* Category */}
                        <td>
                          <div className="cell-bold">{record.category}</div>
                          <div className="cell-muted" style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                            {record.facility_detail ? (
                              <>
                                <MapPin size={12} style={{ color: 'var(--text-muted)' }} />
                                <span>{record.facility_detail.name} ({record.facility_detail.code})</span>
                              </>
                            ) : (
                              <span>No Facility Bound</span>
                            )}
                          </div>
                        </td>

                        {/* Quantities */}
                        <td>
                          <div className="cell-bold">
                            {Number(record.original_value).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 })} {record.original_unit}
                          </div>
                          {record.normalized_unit !== record.original_unit && (
                            <div className="cell-muted">
                              Mapped to {Number(record.normalized_value).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 })} {record.normalized_unit}
                            </div>
                          )}
                        </td>

                        {/* Calculated CO2e */}
                        <td>
                          <div className="co2e-highlight">
                            {Number(record.calculated_co2e).toFixed(4)}
                          </div>
                          <div className="cell-muted" style={{ fontSize: '0.675rem' }}>tonnes CO2e</div>
                        </td>

                        {/* Date Bounds */}
                        <td>
                          <div className="cell-bold" style={{ fontSize: '0.825rem' }}>
                            {record.start_date}
                          </div>
                          {record.start_date !== record.end_date && (
                            <div className="cell-muted" style={{ fontSize: '0.75rem' }}>
                              to {record.end_date}
                            </div>
                          )}
                        </td>

                        {/* Status tags & tooltips */}
                        <td>
                          {isSuspicious ? (
                            <span 
                              className="badge badge-suspicious" 
                              title={record.validation_flags.join(' | ')}
                            >
                              <AlertTriangle size={12} />
                              Flagged ({record.validation_flags.length})
                            </span>
                          ) : isApproved ? (
                            <span className="badge badge-approved">
                              <CheckCircle size={12} />
                              Approved
                            </span>
                          ) : isLocked ? (
                            <span className="badge badge-locked">
                              <Lock size={12} />
                              Audit Locked
                            </span>
                          ) : (
                            <span className="badge badge-pending">
                              <Clock size={12} />
                              Pending
                            </span>
                          )}
                        </td>

                        {/* Actions buttons */}
                        <td>
                          <div style={{ display: 'flex', gap: '0.375rem', justifyContent: 'flex-end' }}>
                            {!isLocked && (
                              <>
                                {!isApproved && (
                                  <button 
                                    className="btn btn-secondary btn-small"
                                    onClick={() => handleApproveRecord(record)}
                                    title="Approve row calculations"
                                  >
                                    <CheckCircle size={12} style={{ color: '#10b981' }} />
                                  </button>
                                )}
                                {isApproved && (
                                  <button 
                                    className="btn btn-secondary btn-small"
                                    onClick={() => handleLockRecord(record)}
                                    title="Lock row for auditor submission"
                                  >
                                    <Lock size={12} style={{ color: '#3b82f6' }} />
                                  </button>
                                )}
                                <button 
                                  className="btn btn-secondary btn-small"
                                  onClick={() => openEditModal(record)}
                                  title="Edit row properties"
                                >
                                  <Edit size={12} />
                                </button>
                              </>
                            )}
                            <button 
                              className="btn btn-secondary btn-small"
                              onClick={() => openAuditModal(record)}
                              title="View audit logs ledger"
                            >
                              <Clock size={12} />
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </main>
      </div>

      {/* Edit Record Modal Dialog */}
      {isEditModalOpen && selectedRecord && (
        <div className="modal-overlay">
          <div className="modal-content">
            <div className="modal-header">
              <h3>Manual Correction - Record #{selectedRecord.id}</h3>
              <button className="modal-close" onClick={() => setIsEditModalOpen(false)}>
                <RefreshCw size={16} />
              </button>
            </div>
            
            <div className="modal-body">
              <div style={{ display: 'flex', gap: '1rem' }}>
                <div className="form-group" style={{ flex: 2 }}>
                  <label className="form-label">Original Physical Value</label>
                  <input 
                    type="number" 
                    className="form-input" 
                    value={editValue}
                    onChange={(e) => setEditValue(e.target.value)}
                  />
                </div>
                <div className="form-group" style={{ flex: 1 }}>
                  <label className="form-label">Unit of Measure</label>
                  <input 
                    type="text" 
                    className="form-input" 
                    value={editUnit}
                    readOnly
                    style={{ opacity: 0.7, background: '#0a0e17' }}
                  />
                </div>
              </div>

              <div className="input-recalc-box">
                <div className="recalc-details">
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', fontWeight: 600 }}>DYNAMIC RECALCULATION ESTIMATION</span>
                  <span style={{ fontSize: '1.25rem', fontWeight: 800, marginTop: '0.25rem' }}>
                    {selectedRecord.original_value !== editValue ? (
                      <span style={{ color: '#10b981' }}>
                        Recalculating...
                      </span>
                    ) : (
                      <span>{Number(selectedRecord.calculated_co2e).toFixed(4)} tCO2e</span>
                    )}
                  </span>
                </div>
                <TrendingUp size={24} style={{ color: '#3b82f6', opacity: 0.5 }} />
              </div>

              <div className="form-group">
                <label className="form-label" style={{ color: '#fbbf24', display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                  <Info size={12} />
                  Written Auditor Justification (Mandatory)
                </label>
                <textarea 
                  className="form-textarea"
                  placeholder="Explain why this manual modification is being made (e.g. key-punch data entry error corrected from raw invoice, plant lookup corrected)."
                  value={editJustification}
                  onChange={(e) => setEditJustification(e.target.value)}
                />
              </div>
            </div>

            <div className="modal-footer">
              <button className="btn btn-secondary" onClick={() => setIsEditModalOpen(false)}>Cancel</button>
              <button className="btn btn-primary" onClick={handleUpdateSubmit}>
                Save & Recalculate
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Audit Log Timeline Ledger Modal */}
      {isAuditModalOpen && selectedRecord && (
        <div className="modal-overlay">
          <div className="modal-content" style={{ maxWidth: '640px' }}>
            <div className="modal-header">
              <h3>Audit Trail Ledger - Record #{selectedRecord.id}</h3>
              <button className="modal-close" onClick={() => setIsAuditModalOpen(false)}>
                <RefreshCw size={16} />
              </button>
            </div>
            
            <div className="modal-body" style={{ maxHeight: '60vh' }}>
              <div style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid var(--card-border)', borderRadius: '10px', padding: '1rem', marginBottom: '1rem', fontSize: '0.825rem' }}>
                <strong>Original JSON Payload:</strong>
                <pre style={{ fontSize: '0.7rem', color: 'var(--text-secondary)', overflowX: 'auto', background: '#0a0e17', padding: '0.75rem', borderRadius: '6px', marginTop: '0.5rem', fontFamily: 'monospace' }}>
                  {JSON.stringify(selectedRecord.raw_payload, null, 2)}
                </pre>
              </div>

              <div className="audit-timeline">
                {selectedRecord.audit_logs && selectedRecord.audit_logs.length > 0 ? (
                  selectedRecord.audit_logs.map((log, idx) => (
                    <div className={`audit-item ${idx === 0 ? 'active' : ''}`} key={log.id}>
                      <div className="audit-dot" />
                      <div className="audit-item-meta">
                        <span style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', color: 'var(--text-primary)', fontWeight: 700 }}>
                          <User size={12} />
                          {log.changed_by_detail?.username || 'System Engine'}
                        </span>
                        <span>{new Date(log.changed_at).toLocaleString()}</span>
                      </div>
                      <div className="audit-item-content">
                        <div style={{ fontWeight: 700, color: log.action === 'INGEST' ? '#10b981' : log.action === 'EDIT' ? '#fbbf24' : '#3b82f6', fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                          Action: {log.action}
                        </div>
                        <div className="audit-justification">
                          &ldquo;{log.justification}&rdquo;
                        </div>
                        {log.changes && Object.keys(log.changes).length > 0 && (
                          <div className="audit-diff">
                            <strong>Modified fields:</strong>
                            {Object.entries(log.changes).map(([field, diff]) => (
                              <div key={field} style={{ marginTop: '0.25rem' }}>
                                &bull; {field}: {JSON.stringify(diff[0])} &rarr; {JSON.stringify(diff[1])}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  ))
                ) : (
                  <div style={{ color: 'var(--text-muted)', fontSize: '0.825rem', textAlign: 'center', padding: '1rem' }}>
                    No audit records registered. Row has not been edited.
                  </div>
                )}
              </div>
            </div>

            <div className="modal-footer">
              <button className="btn btn-primary" onClick={() => setIsAuditModalOpen(false)}>Done</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
