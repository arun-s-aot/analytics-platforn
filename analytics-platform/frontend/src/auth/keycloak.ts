import Keycloak from "keycloak-js";

// Auth Code + PKCE against the dev realm. The tenant key is carried in the
// token (tenant_key claim) and enforced server-side — the frontend never sends
// a tenant identifier itself.
export const keycloak = new Keycloak({
  url: import.meta.env.VITE_KEYCLOAK_URL ?? "http://localhost:8080",
  realm: import.meta.env.VITE_KEYCLOAK_REALM ?? "analytics",
  clientId: import.meta.env.VITE_KEYCLOAK_CLIENT ?? "analytics-platform",
});

export async function initAuth(): Promise<boolean> {
  return keycloak.init({ onLoad: "login-required", pkceMethod: "S256" });
}

export function token(): string | undefined {
  return keycloak.token;
}
