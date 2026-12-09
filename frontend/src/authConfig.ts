import { Configuration, PublicClientApplication } from "@azure/msal-browser";

const clientId = (import.meta.env.VITE_ENTRA_CLIENT_ID || "").trim();
const tenantId = (import.meta.env.VITE_ENTRA_TENANT_ID || "common").trim();

export const isEntraConfigured = Boolean(clientId);

export const apiScopes: string[] = clientId
  ? [`api://${clientId}/access_as_user`]
  : [];

export const loginRequest = {
  scopes: ["openid", "profile", "email", ...apiScopes],
};

const msalConfig: Configuration = {
  auth: {
    clientId: clientId || "00000000-0000-0000-0000-000000000000",
    authority: `https://login.microsoftonline.com/${tenantId}`,
    redirectUri: window.location.origin,
    postLogoutRedirectUri: window.location.origin,
  },
  cache: {
    cacheLocation: "sessionStorage",
    storeAuthStateInCookie: false,
  },
};

export const msalInstance = new PublicClientApplication(msalConfig);
