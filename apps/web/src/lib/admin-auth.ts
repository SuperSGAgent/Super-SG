export function hasAdminPermission(token = process.env.NEXT_PUBLIC_API_TOKEN): boolean {
  if (!token) return false;
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) as { permissions?: string[]; scope?: string };
    const permissions = new Set([...(payload.permissions ?? []), ...(payload.scope?.split(" ") ?? [])]);
    return ["listing:acquire", "listing:review", "admin:data", "admin:model", "admin:release", "admin:audit"].some((permission) => permissions.has(permission));
  } catch { return false; }
}

export const hasAcquisitionPermission = hasAdminPermission;
