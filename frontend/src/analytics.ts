declare global {
  interface Window {
    dataLayer: unknown[];
    gtag?: (...args: unknown[]) => void;
  }
}

const GA4_ID = (import.meta.env.VITE_GA4_MEASUREMENT_ID || "").trim();
let initialized = false;

export function initAnalytics(): void {
  if (initialized || !GA4_ID) {
    return;
  }
  initialized = true;

  window.dataLayer = window.dataLayer || [];
  // gtag.js requires the real `arguments` object in dataLayer, not a rest-parameter Array
  window.gtag = function gtag() {
    // eslint-disable-next-line prefer-rest-params
    window.dataLayer.push(arguments);
  };

  const script = document.createElement("script");
  script.async = true;
  script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(GA4_ID)}`;
  document.head.appendChild(script);

  window.gtag("js", new Date());
  window.gtag("config", GA4_ID, {
    send_page_view: true,
    debug_mode: true,
  });
}

export function trackEvent(
  eventName: string,
  params: Record<string, string | number | boolean> = {}
): void {
  if (!GA4_ID || typeof window.gtag !== "function") {
    return;
  }
  window.gtag("event", eventName, params);
}

export function getMeasurementId(): string {
  return GA4_ID;
}
