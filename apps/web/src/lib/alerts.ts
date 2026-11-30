import { apiJson, writeHeaders } from "@/lib/api";
import type { AlertKind, ChannelKind, Delivery } from "@/lib/alerts-format";
import type { Tenant } from "@/lib/runs";

export type AlertChannel = {
  id: string;
  name: string;
  kind: ChannelKind;
  urlHint: string;
  kinds: AlertKind[];
  enabled: boolean;
  createdAt: string;
  lastDelivery: Delivery | null;
};

export type CurrentAlert = {
  key: string;
  kind: AlertKind;
  kindLabel: string;
  title: string;
  detail: string;
  link: string;
  occurredAt: string | null;
  pendingFor: string[];
};

export type AlertsView = {
  tenant: Tenant;
  kinds: { kind: AlertKind; label: string }[];
  channels: AlertChannel[];
  alerts: CurrentAlert[];
};

export type DeliveryResult = {
  channelId: string;
  channelName: string;
  status: Delivery["status"];
  alertCount: number;
  httpStatus: number | null;
  error: string | null;
};

const json = () => writeHeaders({ "Content-Type": "application/json" });

export function getAlerts(): Promise<AlertsView> {
  return apiJson<AlertsView>("/alerts");
}

export function addChannel(body: { name: string; kind: ChannelKind; url: string; kinds: AlertKind[] }): Promise<AlertChannel> {
  return apiJson<AlertChannel>("/alerts/channels", { method: "POST", headers: json(), body: JSON.stringify(body) });
}

export function updateChannel(id: string, body: { kinds?: AlertKind[]; enabled?: boolean }): Promise<AlertChannel> {
  return apiJson<AlertChannel>(`/alerts/channels/${encodeURIComponent(id)}`, { method: "PUT", headers: json(), body: JSON.stringify(body) });
}

export async function removeChannel(id: string): Promise<void> {
  await apiJson<null>(`/alerts/channels/${encodeURIComponent(id)}`, { method: "DELETE", headers: writeHeaders() });
}

export function testChannel(id: string): Promise<DeliveryResult> {
  return apiJson<DeliveryResult>(`/alerts/channels/${encodeURIComponent(id)}/test`, { method: "POST", headers: writeHeaders() });
}

export function sendNow(): Promise<DeliveryResult[]> {
  return apiJson<DeliveryResult[]>("/alerts/dispatch", { method: "POST", headers: writeHeaders() });
}
