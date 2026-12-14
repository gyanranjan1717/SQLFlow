const API_BASE = `${import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'}/api`;

export async function fetchHealth() {
  const res = await fetch(`${import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'}/health`);
  if (!res.ok) throw new Error('Health check failed');
  return res.json();
}

export async function fetchTables() {
  const res = await fetch(`${API_BASE}/tables`);
  if (!res.ok) throw new Error('Failed to fetch tables');
  return res.json();
}

export async function fetchTableData(tableName) {
  const res = await fetch(`${API_BASE}/tables/${tableName}`);
  if (!res.ok) throw new Error(`Failed to fetch table ${tableName}`);
  return res.json();
}

export async function fetchExamples() {
  const res = await fetch(`${API_BASE}/examples`);
  if (!res.ok) throw new Error('Failed to fetch examples');
  return res.json();
}

export async function formatSql(query) {
  const res = await fetch(`${API_BASE}/format`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query })
  });
  if (!res.ok) throw new Error('Failed to format query');
  return res.json();
}

export async function visualizeQuery(query, datasetName = 'employees', customTables = null) {
  const res = await fetch(`${API_BASE}/visualize`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      query,
      dataset_name: datasetName,
      custom_tables: customTables
    })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Network error' }));
    throw new Error(err.detail || 'Execution failed');
  }
  return res.json();
}

export async function createManualTable(tableName, columns, rows) {
  const res = await fetch(`${API_BASE}/tables/create`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      table_name: tableName,
      columns,
      rows
    })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to create table' }));
    throw new Error(err.detail || 'Failed to create table');
  }
  return res.json();
}

export async function uploadDatasets(files, tableName = null) {
  const formData = new FormData();
  if (tableName) {
    formData.append('table_name', tableName);
  }
  for (const file of files) {
    formData.append('files', file);
  }

  const res = await fetch(`${API_BASE}/upload`, {
    method: 'POST',
    body: formData
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Upload failed' }));
    throw new Error(err.detail || 'Upload failed');
  }
  return res.json();
}

export async function extractTableFromImage(file) {
  const formData = new FormData();
  formData.append('file', file);

  const res = await fetch(`${API_BASE}/ocr/extract-table`, {
    method: 'POST',
    body: formData
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'OCR extraction failed' }));
    throw new Error(err.detail || 'OCR extraction failed');
  }
  return res.json();
}

export async function extractQueryFromImage(file) {
  const formData = new FormData();
  formData.append('file', file);

  const res = await fetch(`${API_BASE}/ocr/extract-query`, {
    method: 'POST',
    body: formData
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Query extraction failed' }));
    throw new Error(err.detail || 'Query extraction failed');
  }
  return res.json();
}

// =============================================================================
// ADMIN API SERVICES
// =============================================================================

export async function verifyAdminPin(pin) {
  const res = await fetch(`${API_BASE}/admin/verify-pin`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pin })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Invalid PIN' }));
    throw new Error(err.detail || 'Invalid Admin PIN');
  }
  return res.json();
}

export async function fetchAdminSettings() {
  const res = await fetch(`${API_BASE}/admin/settings`);
  if (!res.ok) throw new Error('Failed to fetch admin settings');
  return res.json();
}

export async function updateAdminSettings(settings) {
  const res = await fetch(`${API_BASE}/admin/settings`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(settings)
  });
  if (!res.ok) throw new Error('Failed to update admin settings');
  return res.json();
}

export async function fetchLiveModels() {
  const res = await fetch(`${API_BASE}/admin/models`);
  if (!res.ok) throw new Error('Failed to fetch live models');
  return res.json();
}

// =============================================================================
// DATA ENGINEERING WORKBENCH & AI NL2SQL SERVICES
// =============================================================================

export async function fetchWarehouseTables() {
  const res = await fetch(`${API_BASE}/warehouse/tables`);
  if (!res.ok) throw new Error('Failed to fetch warehouse tables');
  return res.json();
}

export async function validatePipeline() {
  const res = await fetch(`${API_BASE}/pipeline/validate`, { method: 'POST' });
  if (!res.ok) throw new Error('Data quality validation failed');
  return res.json();
}

export async function runEltPipeline() {
  const res = await fetch(`${API_BASE}/pipeline/run`, { method: 'POST' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Pipeline run failed' }));
    throw new Error(err.detail || 'Pipeline run failed');
  }
  return res.json();
}

export async function fetchPipelineRuns(limit = 15) {
  const res = await fetch(`${API_BASE}/pipeline/runs?limit=${limit}`);
  if (!res.ok) throw new Error('Failed to fetch pipeline runs');
  return res.json();
}

export async function fetchWarehouseLineage() {
  const res = await fetch(`${API_BASE}/lineage`);
  if (!res.ok) throw new Error('Failed to fetch column lineage');
  return res.json();
}

export async function traceQueryLineage(query) {
  const res = await fetch(`${API_BASE}/lineage/query`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query })
  });
  if (!res.ok) throw new Error('Failed to trace query lineage');
  return res.json();
}

export async function exportParquet(tableName, partitionBy = null, uploadToR2 = false) {
  const res = await fetch(`${API_BASE}/export/parquet`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      table_name: tableName,
      partition_by: partitionBy,
      upload_to_r2: uploadToR2
    })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Parquet export failed' }));
    throw new Error(err.detail || 'Parquet export failed');
  }
  return res.json();
}

export function getParquetDownloadUrl(tableName) {
  return `${API_BASE}/export/parquet/${encodeURIComponent(tableName)}/download`;
}

export async function generateSqlFromPrompt(prompt, activeTable = null) {
  const res = await fetch(`${API_BASE}/nl2sql`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt, active_table: activeTable })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'NL2SQL generation failed' }));
    throw new Error(err.detail || 'NL2SQL generation failed');
  }
  return res.json();
}

export async function fetchPipelineSchedule() {
  const res = await fetch(`${API_BASE}/pipeline/schedule`);
  if (!res.ok) throw new Error('Failed to fetch pipeline schedule');
  return res.json();
}

export async function updatePipelineSchedule(enabled, intervalMinutes = 15, webhookUrl = '') {
  const res = await fetch(`${API_BASE}/pipeline/schedule`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      enabled,
      interval_minutes: intervalMinutes,
      webhook_url: webhookUrl
    })
  });
  if (!res.ok) throw new Error('Failed to update schedule');
  return res.json();
}

export async function profileSqlQuery(query) {
  const res = await fetch(`${API_BASE}/profile`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Profiling failed' }));
    throw new Error(err.detail || 'Profiling failed');
  }
  return res.json();
}

export async function optimizeSqlQuery(query) {
  const res = await fetch(`${API_BASE}/optimize`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Optimization failed' }));
    throw new Error(err.detail || 'Optimization failed');
  }
  return res.json();
}
