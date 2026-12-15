export interface TagRecord {
  id: number;
  tag: string;
  param: string;
  plant: string;
  area: string;
  unit: string;
  value: number;
  ma: number;
  raw: number | null;
  fault: boolean;
  limit: number;
  highHigh: number;
  limitLow?: number | null;
  lrv?: number;
  urv?: number;
  board?: number;
  pin?: string;
  sessionName?: string;
  description?: string;
  register: number;
  online: boolean;
  tone: "normal" | "warning";
  lastSeen: string;
  quality: string;
  calibration: string;
  isHardwareLive: boolean;
  channelKey?: string;
}

export interface AlarmRecord {
  id: number;
  level: "Critical" | "High" | "Advisory" | string;
  state: "Active" | "Unacknowledged" | "Acknowledged" | "Cleared" | string;
  created_at: string;
  tag: string;
  message: string;
  area: string;
  value: string;
  duration: string;
  acknowledged: number;
  ageHours?: number;
}

export interface AreaRow {
  name: string;
  screens: number;
  health: number;
  status: string;
}

export type TrendSeriesPoint = {
  time: string;
} & Record<string, string | number | null>;

export interface DashboardPayload {
  source: string;
  deviceIp: string;
  lastWrite: string | null;
  lastWriteSecondsAgo: number | null;
  kpis: {
    totalTags: number;
    onlineCount: number;
    offlineCount: number;
    activeAlarms: number;
    advisoryAlarms: number;
    systemHealth: number;
    historianCount: number;
  };
  criticalSensors: TagRecord[];
  tags: TagRecord[];
  alarms: AlarmRecord[];
  areaRows: AreaRow[];
  trendSeries: TrendSeriesPoint[];
}

export interface TagTrendResponse {
  source: string;
  range: string;
  tag: TagRecord;
  stats: {
    current: number;
    average: number;
    minimum: number;
    maximum: number;
    limit: number;
    loopCurrentMa: number;
    rawAdc: number | null;
    dataQualityPct: number;
  };
  points: {
    time: string;
    label: string;
    value: number;
    ma: number | null;
    raw: number | null;
    fault: boolean;
  }[];
}

export interface HistorianChannelReading {
  raw: number | null;
  ma: number | null;
  value: number | null;
  fault: boolean;
  pin?: string;
  board?: number;
}

export interface HistorianRow {
  id: number;
  received_at: string;
  device_ip: string;
  mqtt_topic: string;
  channels: Record<string, HistorianChannelReading>;
}

export interface NotificationRecipient {
  initials: string;
  name: string;
  detail: string;
  tier: string;
}

export interface SystemConfig {
  stationName: string;
  siteCode: string;
  dashboardPath: string;
  timezone: string;
  scanInterval: number;
  staleTimeout: number;
  brokerAddress: string;
  brokerPort: number;
  mqttTopic?: string;
  clientId: string;
  keepalive: number;
  storageFile: string;
  retentionDays: number;
  writeInterval: number;
  maxDiskGb: number;
  toggles: {
    autoConnect: boolean;
    autoLog: boolean;
    sms: boolean;
    email: boolean;
    tls: boolean;
    stale: boolean;
  };
  recipients?: NotificationRecipient[];
  lastSaved: string;
}

export interface UserProfile {
  firstName: string;
  lastName: string;
  email: string;
  phone: string;
  employeeId: string;
  role: string;
  department: string;
  shift: string;
  language: string;
  timezone: string;
}
