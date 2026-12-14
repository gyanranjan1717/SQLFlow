import React, { useState, useEffect } from 'react';
import {
  X,
  Layers,
  Play,
  RefreshCw,
  Download,
  CloudUpload,
  GitBranch,
  Activity,
  CheckCircle2,
  XCircle,
  Database,
  ArrowRight,
  Clock,
  Bell
} from 'lucide-react';
import {
  fetchWarehouseTables,
  runEltPipeline,
  fetchPipelineRuns,
  fetchWarehouseLineage,
  traceQueryLineage,
  exportParquet,
  getParquetDownloadUrl,
  fetchPipelineSchedule,
  updatePipelineSchedule
} from '../services/api';

export default function WarehouseWorkbenchModal({
  isOpen,
  onClose,
  currentQuery,
  onRunQueryInVisualizer,
  onWarehouseUpdated
}) {
  const [activeTab, setActiveTab] = useState('medallion'); // 'medallion' | 'lineage' | 'runs'
  const [tables, setTables] = useState([]);
  const [r2Configured, setR2Configured] = useState(false);
  const [runs, setRuns] = useState([]);
  const [lineageData, setLineageData] = useState(null);
  const [queryLineage, setQueryLineage] = useState(null);
  const [loading, setLoading] = useState(false);
  const [runningElt, setRunningElt] = useState(false);
  const [exportStatus, setExportStatus] = useState(null);
  const [partitionCol, setPartitionCol] = useState({});
  const [scheduleEnabled, setScheduleEnabled] = useState(false);
  const [scheduleInterval, setScheduleInterval] = useState(15);
  const [webhookUrl, setWebhookUrl] = useState('');
  const [savingSchedule, setSavingSchedule] = useState(false);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [whRes, runsRes, linRes, schedRes] = await Promise.all([
        fetchWarehouseTables(),
        fetchPipelineRuns(15),
        fetchWarehouseLineage(),
        fetchPipelineSchedule()
      ]);
      setTables(whRes.tables || []);
      setR2Configured(Boolean(whRes.r2_configured));
      setRuns(runsRes.runs || []);
      setLineageData(linRes);
      setScheduleEnabled(Boolean(schedRes.enabled));
      setScheduleInterval(schedRes.interval_minutes || 15);
    } catch (e) {
      console.error('Workbench load error:', e);
    } finally {
      setLoading(false);
    }
  };

  const handleSaveSchedule = async (nextEnabled = scheduleEnabled) => {
    setSavingSchedule(true);
    try {
      const res = await updatePipelineSchedule(nextEnabled, Number(scheduleInterval), webhookUrl);
      setScheduleEnabled(Boolean(res.enabled));
      setExportStatus({
        type: 'success',
        message: res.enabled
          ? `APScheduler Cron enabled: running every ${res.interval_minutes} min.${res.next_run_time ? ` Next run: ${res.next_run_time}` : ''}`
          : 'APScheduler Cron paused.'
      });
    } catch (e) {
      setExportStatus({ type: 'error', message: e.message });
    } finally {
      setSavingSchedule(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      loadAll();
      setExportStatus(null);
    }
  }, [isOpen]);

  const handleRunElt = async () => {
    setRunningElt(true);
    setExportStatus(null);
    try {
      const res = await runEltPipeline();
      setExportStatus({
        type: res.success ? 'success' : 'error',
        message: `${res.details} (${res.duration_ms} ms)`
      });
      await loadAll();
      if (onWarehouseUpdated) onWarehouseUpdated();
    } catch (e) {
      setExportStatus({ type: 'error', message: e.message });
    } finally {
      setRunningElt(false);
    }
  };

  const handleExportParquet = async (tableName, uploadR2 = false) => {
    setExportStatus(null);
    try {
      const part = partitionCol[tableName] || null;
      const res = await exportParquet(tableName, part, uploadR2);
      if (uploadR2) {
        setExportStatus({
          type: res.r2_status === 'uploaded' ? 'success' : 'warn',
          message:
            res.r2_status === 'uploaded'
              ? `Uploaded ${res.file_count} Parquet file(s) (${res.total_bytes} bytes) to R2: ${res.r2_keys.join(', ')}`
              : `Parquet generated (${res.total_bytes} bytes). R2 status: ${res.r2_status} (add R2_* keys to backend/.env to enable cloud upload).`
        });
      } else {
        window.open(getParquetDownloadUrl(tableName), '_blank');
        setExportStatus({
          type: 'success',
          message: `Exported ${tableName}.parquet (${res.total_bytes} bytes, ${res.row_count} rows).`
        });
      }
    } catch (e) {
      setExportStatus({ type: 'error', message: e.message });
    }
  };

  const handleTraceCurrentQuery = async () => {
    if (!currentQuery?.trim()) return;
    try {
      const res = await traceQueryLineage(currentQuery);
      setQueryLineage(res);
    } catch (e) {
      setQueryLineage({ success: false, error: e.message, columns: [] });
    }
  };

  if (!isOpen) return null;

  const layers = [
    { key: 'bronze', label: 'Bronze (raw_*)', color: 'amber', desc: 'Raw ingested source tables' },
    { key: 'silver', label: 'Silver (stg_*)', color: 'slate', desc: 'Deduplicated & type-cast dbt models' },
    { key: 'gold', label: 'Gold (dim_* / fct_*)', color: 'cyan', desc: 'Star-schema analytics marts' }
  ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-md animate-fade-in">
      <div className="glass-dropdown w-full max-w-5xl rounded-2xl border border-white/10 shadow-2xl overflow-hidden flex flex-col max-h-[88vh]">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-4 border-b border-white/10 bg-surface-200">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-xl bg-cyan-500/20 text-cyan-400 border border-cyan-500/30">
              <Layers className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white flex items-center gap-2">
                Data Engineering Workbench
                <span className="text-[10px] font-bold uppercase px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                  dbt-duckdb · Medallion
                </span>
              </h2>
              <p className="text-xs text-text-muted">
                Persistent DuckDB Warehouse, Quality Gates, sqlglot Lineage & Parquet / R2 Export
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={handleRunElt}
              disabled={runningElt}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-white shadow-lg disabled:opacity-50 transition-all"
            >
              {runningElt ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5 fill-current" />}
              <span>{runningElt ? 'Running dbt ELT...' : 'Run ELT Pipeline'}</span>
            </button>
            <button
              onClick={onClose}
              className="p-1.5 text-text-muted hover:text-white rounded-lg hover:bg-white/5 transition"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Sub-navigation Tabs */}
        <div className="flex items-center gap-2 px-6 py-2.5 bg-surface-100/70 border-b border-white/10 text-xs">
          <button
            onClick={() => setActiveTab('medallion')}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition ${
              activeTab === 'medallion' ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/30' : 'text-slate-400 hover:text-white'
            }`}
          >
            <Database className="w-3.5 h-3.5" />
            <span>Medallion Warehouse & Parquet</span>
          </button>
          <button
            onClick={() => setActiveTab('lineage')}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition ${
              activeTab === 'lineage' ? 'bg-purple-500/20 text-purple-300 border border-purple-500/30' : 'text-slate-400 hover:text-white'
            }`}
          >
            <GitBranch className="w-3.5 h-3.5" />
            <span>Column Lineage (sqlglot)</span>
          </button>
          <button
            onClick={() => setActiveTab('runs')}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition ${
              activeTab === 'runs' ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30' : 'text-slate-400 hover:text-white'
            }`}
          >
            <Activity className="w-3.5 h-3.5" />
            <span>Pipeline Run Logs ({runs.length})</span>
          </button>
        </div>

        {/* Status Banner */}
        {exportStatus && (
          <div className={`px-6 py-2.5 text-xs font-medium border-b flex items-center gap-2 ${
            exportStatus.type === 'success'
              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
              : exportStatus.type === 'warn'
              ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
              : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
          }`}>
            {exportStatus.type === 'error' ? <XCircle className="w-4 h-4 shrink-0" /> : <CheckCircle2 className="w-4 h-4 shrink-0" />}
            <span>{exportStatus.message}</span>
          </div>
        )}

        {/* Body */}
        <div className="p-6 overflow-y-auto flex-1 space-y-5">
          {loading ? (
            <div className="py-12 text-center text-slate-400 text-sm flex flex-col items-center gap-2">
              <RefreshCw className="w-6 h-6 animate-spin text-cyan-400" />
              Loading DuckDB Warehouse metadata...
            </div>
          ) : activeTab === 'medallion' ? (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
              {layers.map((layer) => {
                const layerTables = tables.filter((t) => t.layer === layer.key);
                return (
                  <div key={layer.key} className="rounded-xl bg-surface-200/70 border border-white/10 p-4 space-y-3">
                    <div>
                      <h3 className="text-xs font-extrabold uppercase tracking-wider text-white">
                        {layer.label}
                      </h3>
                      <p className="text-[11px] text-slate-400 mt-0.5">{layer.desc}</p>
                    </div>
                    <div className="space-y-2.5">
                      {layerTables.map((tbl) => (
                        <div key={tbl.table_name} className="p-3 rounded-lg bg-surface-100/80 border border-white/5 space-y-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono text-xs font-bold text-cyan-300">{tbl.table_name}</span>
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-white/5 text-slate-300">
                              {tbl.row_count} rows
                            </span>
                          </div>
                          <div className="flex flex-wrap gap-1">
                            {tbl.columns.slice(0, 5).map((c) => (
                              <span key={c.name} className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-black/30 text-slate-400">
                                {c.name}
                              </span>
                            ))}
                            {tbl.columns.length > 5 && (
                              <span className="text-[10px] text-slate-500">+{tbl.columns.length - 5} more</span>
                            )}
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5 pt-1">
                            <button
                              onClick={() => {
                                onRunQueryInVisualizer(`SELECT * FROM ${tbl.table_name} LIMIT 20;`, tbl.table_name);
                                onClose();
                              }}
                              className="text-[11px] font-semibold px-2 py-1 rounded bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30 transition"
                            >
                              Query
                            </button>
                            {layer.key === 'gold' && (
                              <>
                                <select
                                  value={partitionCol[tbl.table_name] || ''}
                                  onChange={(e) => setPartitionCol({ ...partitionCol, [tbl.table_name]: e.target.value })}
                                  className="text-[10px] bg-surface-200 text-slate-300 border border-white/10 rounded px-1.5 py-1"
                                  title="Optional Parquet partition column"
                                >
                                  <option value="">Single .parquet</option>
                                  {tbl.columns.map((c) => (
                                    <option key={c.name} value={c.name}>Partition: {c.name}</option>
                                  ))}
                                </select>
                                <button
                                  onClick={() => handleExportParquet(tbl.table_name, false)}
                                  className="flex items-center gap-1 text-[11px] font-semibold px-2 py-1 rounded bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 transition"
                                  title="Download Parquet file"
                                >
                                  <Download className="w-3 h-3" />
                                  <span>Parquet</span>
                                </button>
                                <button
                                  onClick={() => handleExportParquet(tbl.table_name, true)}
                                  className="flex items-center gap-1 text-[11px] font-semibold px-2 py-1 rounded bg-purple-500/15 hover:bg-purple-500/25 text-purple-300 border border-purple-500/30 transition"
                                  title={r2Configured ? 'Upload Parquet to Cloudflare R2' : 'R2 upload (configure R2_* env vars in backend/.env)'}
                                >
                                  <CloudUpload className="w-3 h-3" />
                                  <span>R2</span>
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          ) : activeTab === 'lineage' ? (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-surface-200/80 border border-white/10 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-bold text-white uppercase tracking-wider">
                      Trace Active SQL Editor Query Lineage
                    </h3>
                    <p className="text-[11px] text-slate-400">
                      Uses <code className="text-purple-300">sqlglot.lineage</code> to resolve output columns back to source columns
                    </p>
                  </div>
                  <button
                    onClick={handleTraceCurrentQuery}
                    className="px-3 py-1.5 rounded-lg bg-purple-500/20 hover:bg-purple-500/30 text-purple-300 border border-purple-500/30 text-xs font-semibold transition"
                  >
                    Trace Editor Query
                  </button>
                </div>
                {queryLineage && (
                  <div className="space-y-1.5 pt-1">
                    {queryLineage.error && <p className="text-xs text-rose-400">{queryLineage.error}</p>}
                    {queryLineage.columns?.map((col) => (
                      <div key={col.output_column} className="flex flex-wrap items-center gap-2 text-xs bg-black/25 px-3 py-1.5 rounded-lg border border-white/5">
                        <span className="font-mono font-bold text-cyan-300">{col.output_column}</span>
                        <ArrowRight className="w-3.5 h-3.5 text-slate-500" />
                        <span className="font-mono text-slate-300">
                          {col.upstream_sources.length > 0 ? col.upstream_sources.join(', ') : 'computed / literal'}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="space-y-3">
                <h3 className="text-xs font-bold text-white uppercase tracking-wider">
                  Gold Mart End-to-End Column Lineage (Bronze → Silver → Gold)
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  {lineageData?.models?.map((m) => (
                    <div key={m.model} className="p-4 rounded-xl bg-surface-200/70 border border-white/10 space-y-2.5">
                      <div className="font-mono text-xs font-bold text-cyan-300 border-b border-white/10 pb-2">
                        {m.model}
                      </div>
                      <div className="space-y-1.5 max-h-60 overflow-y-auto pr-1">
                        {m.columns.map((c) => (
                          <div key={c.gold_column} className="text-[11px] bg-black/20 p-2 rounded border border-white/5 space-y-0.5">
                            <div className="font-mono font-bold text-white">{c.gold_column}</div>
                            <div className="text-slate-400 font-mono text-[10px]">
                              Silver: {c.silver_sources.join(', ') || 'derived'}
                            </div>
                            <div className="text-amber-300/90 font-mono text-[10px]">
                              Bronze: {c.bronze_sources.join(', ') || 'derived'}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              {/* APScheduler Cron & Quality-Gate Webhook Controls */}
              <div className="p-4 rounded-xl bg-surface-200/80 border border-white/10 flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <div className="flex items-center gap-1.5 text-cyan-300 font-bold">
                    <Clock className="w-4 h-4" />
                    <span>APScheduler Cron:</span>
                  </div>
                  <button
                    onClick={() => handleSaveSchedule(!scheduleEnabled)}
                    disabled={savingSchedule}
                    className={`px-2.5 py-1 rounded-lg font-bold border transition ${
                      scheduleEnabled
                        ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                        : 'bg-surface-100 text-slate-400 border-white/10'
                    }`}
                  >
                    {scheduleEnabled ? 'ON (Active)' : 'OFF (Paused)'}
                  </button>
                  <select
                    value={scheduleInterval}
                    onChange={(e) => setScheduleInterval(Number(e.target.value))}
                    className="bg-surface-100 text-slate-200 border border-white/10 rounded-lg px-2 py-1 text-xs"
                  >
                    <option value={5}>Every 5 min</option>
                    <option value={15}>Every 15 min</option>
                    <option value={30}>Every 30 min</option>
                    <option value={60}>Every 60 min</option>
                  </select>
                </div>

                <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[240px] justify-end">
                  <div className="relative flex-1 max-w-xs flex items-center">
                    <Bell className="w-3.5 h-3.5 text-amber-400 absolute left-2.5 pointer-events-none" />
                    <input
                      type="text"
                      value={webhookUrl}
                      onChange={(e) => setWebhookUrl(e.target.value)}
                      placeholder="Optional Slack / Webhook URL for Quality FAIL alerts..."
                      className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg bg-surface-100 text-slate-200 placeholder:text-slate-500 border border-white/10 focus:border-cyan-500/50 focus:outline-none"
                    />
                  </div>
                  <button
                    onClick={() => handleSaveSchedule(scheduleEnabled)}
                    disabled={savingSchedule}
                    className="px-3 py-1.5 rounded-lg bg-cyan-500/20 hover:bg-cyan-500/30 text-cyan-300 border border-cyan-500/30 text-xs font-semibold transition"
                  >
                    {savingSchedule ? 'Saving...' : 'Save Schedule'}
                  </button>
                </div>
              </div>

              <div className="rounded-xl bg-surface-200/70 border border-white/10 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-surface-100 text-slate-400 uppercase text-[10px] border-b border-white/10">
                    <tr>
                      <th className="px-3 py-2.5">Run ID</th>
                      <th className="px-3 py-2.5">Trigger</th>
                      <th className="px-3 py-2.5">Status</th>
                      <th className="px-3 py-2.5">Quality</th>
                      <th className="px-3 py-2.5">CDC (Ins / Upd / Skip)</th>
                      <th className="px-3 py-2.5">Watermark</th>
                      <th className="px-3 py-2.5">Duration</th>
                      <th className="px-3 py-2.5">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/5 text-slate-200">
                    {runs.map((r) => (
                      <tr key={r.run_id} className="hover:bg-white/5">
                        <td className="px-3 py-2.5 font-mono text-cyan-300">{r.run_id}</td>
                        <td className="px-3 py-2.5 capitalize">{r.trigger_type}</td>
                        <td className="px-3 py-2.5">
                          <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                            r.status === 'SUCCESS'
                              ? 'bg-emerald-500/20 text-emerald-300'
                              : r.status === 'BLOCKED_BY_QUALITY_GATE'
                              ? 'bg-amber-500/20 text-amber-300'
                              : 'bg-rose-500/20 text-rose-300'
                          }`}>
                            {r.status}
                          </span>
                        </td>
                        <td className="px-3 py-2.5 font-semibold">{r.quality_status}</td>
                        <td className="px-3 py-2.5 font-mono text-[11px]">
                          <span className="text-emerald-400">+{r.rows_inserted ?? 0}</span>{' / '}
                          <span className="text-amber-300">~{r.rows_updated ?? 0}</span>{' / '}
                          <span className="text-slate-400">={r.rows_skipped ?? 0}</span>
                        </td>
                        <td className="px-3 py-2.5 font-mono text-[10px] text-slate-400">{r.watermark_ts || '—'}</td>
                        <td className="px-3 py-2.5 font-mono">{r.duration_ms} ms</td>
                        <td className="px-3 py-2.5 text-slate-400 text-[11px]">{r.created_at}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
