import type {
  AlarmRecord,
  ArchivedReport,
  DashboardPayload,
  HistorianRow,
  ReportData,
  ReportPeriod,
  SystemConfig,
  TagRecord,
  TagTrendResponse,
  UserProfile,
} from "@/types";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getDashboard: () => request<DashboardPayload>("/api/dashboard"),
  getTrends: (tag: string, range: string) =>
    request<TagTrendResponse>(`/api/trends/${encodeURIComponent(tag)}?range=${encodeURIComponent(range)}`),
  getHistorian: (limit = 50, offset = 0, hours?: number) => {
    const qs = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (hours) qs.set("hours", String(hours));
    return request<{ source: string; total: number; limit: number; offset: number; rows: HistorianRow[] }>(
      `/api/historian?${qs.toString()}`
    );
  },
  getAlarms: (hours: number, severity: string) =>
    request<{
      alarms: AlarmRecord[];
      totalRetained: number;
      counts: { critical: number; high: number; advisory: number; cleared: number };
    }>(`/api/alarms?hours=${hours}&severity=${encodeURIComponent(severity)}`),
  acknowledgeAlarm: (id: number) =>
    request<{ ok: boolean }>(`/api/alarms/${id}/acknowledge`, { method: "POST" }),
  acknowledgeAllAlarms: () =>
    request<{ ok: boolean; acknowledged: number }>("/api/alarms/acknowledge-all", { method: "POST" }),
  getTags: () => request<{ tags: TagRecord[] }>("/api/tags"),
  createTag: (payload: {
    tag: string;
    param: string;
    plant: string;
    area: string;
    unit: string;
    limit_high: number;
    limit_high_high?: number;
    limit_low?: number | null;
    lrv?: number;
    urv?: number;
    board?: number;
    pin?: string | null;
    session_name?: string;
    description?: string;
    baseline_value?: number;
    register?: number;
    calibration?: string;
    is_hardware_live?: boolean;
    channel_key?: string | null;
  }) => request<{ tag: TagRecord }>("/api/tags", { method: "POST", body: JSON.stringify(payload) }),
  updateTag: (
    id: number,
    payload: {
      tag?: string;
      param?: string;
      plant?: string;
      area?: string;
      unit?: string;
      limit_high?: number;
      limit_high_high?: number;
      limit_low?: number | null;
      lrv?: number;
      urv?: number;
      board?: number;
      pin?: string | null;
      session_name?: string;
      description?: string;
      baseline_value?: number;
      register?: number;
      calibration?: string;
      is_hardware_live?: boolean;
      channel_key?: string | null;
    }
  ) => request<{ tag: TagRecord }>(`/api/tags/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteTag: (id: number) => request<{ ok: boolean }>(`/api/tags/${id}`, { method: "DELETE" }),
  getConfig: () => request<SystemConfig>("/api/config"),
  saveConfig: (payload: SystemConfig) =>
    request<SystemConfig>("/api/config", { method: "PUT", body: JSON.stringify(payload) }),
  getProfile: () => request<UserProfile>("/api/profile"),
  saveProfile: (payload: UserProfile) =>
    request<UserProfile>("/api/profile", { method: "PUT", body: JSON.stringify(payload) }),
  getReportPreview: (params: { period: ReportPeriod; date: string; plant: string; shift: string }) => {
    const qs = new URLSearchParams({
      period: params.period,
      date: params.date,
      plant: params.plant,
      shift: params.shift,
    });
    return request<ReportData>(`/api/reports/preview?${qs.toString()}`);
  },
  getReportExportUrl: (params: {
    period: ReportPeriod;
    date: string;
    plant: string;
    shift: string;
    format: "docx" | "pdf";
  }) => {
    const qs = new URLSearchParams({
      period: params.period,
      date: params.date,
      plant: params.plant,
      shift: params.shift,
      format: params.format,
    });
    return `/api/reports/export?${qs.toString()}`;
  },
  getReportArchive: () => request<{ files: ArchivedReport[] }>("/api/reports/archive"),
  archiveReport: (payload: {
    period: ReportPeriod;
    date: string;
    plant: string;
    shift: string;
    format: "docx" | "pdf";
  }) => request<{ ok: boolean; file: ArchivedReport }>("/api/reports/archive", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
};
