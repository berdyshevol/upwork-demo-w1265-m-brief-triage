export const CAP_LABELS: Record<string, string> = {
  billing: "Billing & payments",
  auth_sso: "Accounts & SSO",
  booking: "Booking",
  ecommerce: "Catalogue & ordering",
  erp_crm: "ERP / CRM",
  multilingual: "Multilingual",
  ai_assistant: "AI assistant",
  document_processing: "Documents / OCR",
  mobile: "Mobile / PWA",
  notifications: "Notifications",
  analytics: "Dashboards",
  cms: "Website & CMS",
  data_migration: "Data migration",
  gdpr: "GDPR / EU hosting",
  marketplace: "Marketplace",
  other: "Other",
};

export const capLabel = (c: string) => CAP_LABELS[c] ?? c;

export const ENGINE_LABELS: Record<string, string> = {
  "shared-model": "Model: shared Claude gateway",
  byok: "Model: your own key (OpenAI / Anthropic)",
  rules: "Rules engine (deterministic fallback)",
};
