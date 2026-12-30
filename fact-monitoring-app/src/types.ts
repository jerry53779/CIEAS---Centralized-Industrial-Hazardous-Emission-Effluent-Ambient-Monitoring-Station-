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

export type ReportPeriod = "daily" | "weekly" | "monthly";

export interface ReportBucket {
  label: string;
  key: string;
  weekday?: string;
  sampleCount: number;
  min: number | null;
  avg: number | null;
  max: number | null;
  breaches: number;
  faults?: number;
  pctWithinLimits?: number | null;
}

export interface ReportShiftStat {
  shift: string;
  label: string;
  window: string;
  sampleCount: number;
  expectedSamples: number;
  availabilityPct: number;
  min: number | null;
  avg: number | null;
  max: number | null;
  breaches: number;
  faults: number;
  pctWithinLimits: number | null;
}

export interface ReportSensor {
  id: number;
  tag: string;
  param: string;
  plant: string;
  area: string;
  unit: string;
  board: number;
  pin: string;
  register: number;
  lrv: number | null;
  urv: number | null;
  limitLow: number | null;
  limitHigh: number;
  limitHighHigh: number;
  calibration: string;
  isHardwareLive: boolean;
  channelKey: string;
  sampleCount: number;
  expectedSamples: number;
  min: number | null;
  minAt: string | null;
  max: number | null;
  maxAt: string | null;
  avg: number | null;
  stddev: number | null;
  latestValue: number | null;
  latestMa: number | null;
  latestAt: string | null;
  faultCount: number;
  dataAvailabilityPct: number;
  highBreachCount: number;
  highHighBreachCount: number;
  lowBreachCount: number;
  totalBreachCount: number;
  pctWithinLimits: number | null;
  status: "Compliant" | "Transient Excursion" | "Non-Compliant" | "No Data" | string;
  buckets: ReportBucket[];
  shifts: ReportShiftStat[];
}

export interface ReportBreakdownRow {
  key: string;
  label: string;
  window?: string;
  weekday?: string;
  sampleCount: number;
  avgAvailabilityPct?: number;
  breaches: number;
  faults: number;
  compliancePct: number | null;
  sensors: {
    tag: string;
    unit: string;
    sampleCount: number;
    min: number | null;
    avg: number | null;
    max: number | null;
    breaches: number;
  }[];
}

export interface ReportPlantRollup {
  plant: string;
  totalTags: number;
  liveTags: number;
  offlineTags: number;
  sampleCount: number;
  breaches: number;
  faults: number;
  compliancePct: number | null;
  avgAvailabilityPct: number;
  status: string;
}

export interface ReportAlarmItem {
  id: number;
  level: string;
  state: string;
  createdAt: string;
  tag: string;
  message: string;
  area: string;
  value: string;
  duration: string;
  acknowledged: boolean;
}

export interface ReportData {
  meta: {
    docRef: string;
    fileStem: string;
    title: string;
    period: ReportPeriod;
    targetDate: string;
    shift: string;
    shiftLabel: string;
    periodDisplay: string;
    startLocal: string;
    endLocal: string;
    firstDataAt: string | null;
    lastDataAt: string | null;
    plant: string;
    availablePlants: string[];
    stationName: string;
    siteCode: string;
    timezone: string;
    scanIntervalSeconds: number;
    expectedSamplesPerChannel: number;
    operatorName: string;
    operatorRole: string;
    operatorShift: string;
    operatorEmployeeId: string;
    generatedAt: string;
    dataSource: string;
    fallbackNote: string | null;
  };
  kpis: {
    totalSamples: number;
    windowRows: number;
    activeChannels: number;
    reportingChannels: number;
    overallCompliancePct: number | null;
    avgAvailabilityPct: number;
    totalBreaches: number;
    totalFaults: number;
    totalAlarms: number;
    activeAlarms: number;
    unacknowledgedAlarms: number;
    compliantCount: number;
    excursionCount: number;
    nonCompliantCount: number;
    noDataCount: number;
    dataSource: string;
  };
  observations: {
    executiveSummary: string;
    boardAvailability: string[];
    channelNotes: string[];
    attentionItems: string[];
  };
  sensors: ReportSensor[];
  periodBreakdown: ReportBreakdownRow[];
  plantRollup: ReportPlantRollup[];
  alarms: {
    total: number;
    critical: number;
    high: number;
    advisory: number;
    active: number;
    unacknowledged: number;
    acknowledged: number;
    cleared: number;
    items: ReportAlarmItem[];
  };
  registerSummary: {
    totalTags: number;
    liveCount: number;
    offlineCount: number;
    calibrationValidCount: number;
    calibrationDueCount: number;
    calibrationDueTags: string[];
    instruments: {
      tag: string;
      param: string;
      plant: string;
      area: string;
      unit: string;
      board: number;
      pin: string;
      register: number;
      limitHigh: number;
      limitHighHigh: number;
      calibration: string;
      status: string;
    }[];
  };
}

export interface ArchivedReport {
  filename: string;
  format: string;
  sizeBytes: number;
  createdAt: string;
}
