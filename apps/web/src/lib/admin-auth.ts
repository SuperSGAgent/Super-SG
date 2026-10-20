export type VerifiedPermissions = { token: string; userId: string; permissions: string[] };

export function currentSessionPermissions(session: { access_token: string; user: { id: string; is_anonymous?: boolean } } | null, verified: VerifiedPermissions | null): string[] {
  if (!session || session.user.is_anonymous === true || verified?.token !== session.access_token || verified.userId !== session.user.id) return [];
  return verified.permissions;
}

export function hasAdminPermission(permissions: readonly string[]): boolean {
  return ["listing:acquire", "listing:review", "admin:data", "admin:model", "admin:release", "admin:audit"].some((permission) => permissions.includes(permission));
}
