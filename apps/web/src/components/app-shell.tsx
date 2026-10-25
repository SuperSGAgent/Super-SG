"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, ArrowLeft, Bot, ClipboardList, Cpu, Database, Heart, LayoutDashboard, Search, ShieldCheck, Waypoints } from "lucide-react";
import { cn } from "@/lib/utils";
import { hasAdminPermission } from "@/lib/admin-auth";
import { AccountMenu } from "@/components/account-menu";
import { useAuth } from "@/components/auth-provider";
import { AdminBoundary } from "@/components/admin/admin-boundary";

const navigation = [
  { label: "Super concierge", href: "/rentals", icon: Bot },
  { label: "Browse listings", href: "/rentals/browse", icon: Search },
  { label: "二手好物", href: "/secondhand", icon: Search },
  { label: "出行助手", href: "/travel", icon: Waypoints },
  { label: "Task history", href: "/tasks", icon: ClipboardList },
  { label: "Saved", href: "/saved", icon: Heart },
] as const;

function NavLinks({ mobile = false }: { mobile?: boolean }) {
  const pathname = usePathname();
  return <nav aria-label="Primary navigation" className={cn("flex gap-1", mobile ? "overflow-x-auto px-4 pb-3" : "flex-col")}>
    {navigation.map(({ label, href, icon: Icon }) => {
      const active = pathname === href || (href !== "/rentals" && pathname.startsWith(`${href}/`));
      return <Link key={href} href={href} aria-current={active ? "page" : undefined} className={cn("flex shrink-0 items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2", active ? "bg-sidebar-primary text-sidebar-primary-foreground" : "text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground")}><Icon className="size-4" aria-hidden="true" />{label}</Link>;
    })}
  </nav>;
}

function AdminLink() {
  const auth = useAuth();
  if (!hasAdminPermission(auth.permissions)) return null;
  return <div className="mt-5 border-t pt-5">
    <p className="mb-2 px-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Administrator</p>
    <Link href="/admin" className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-sidebar-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-2"><Database className="size-4" aria-hidden="true" />Admin console</Link>
  </div>;
}

const adminNavigation = [
  { label: "Overview", href: "/admin", icon: LayoutDashboard },
  { label: "Acquisition", href: "/admin/acquisition", icon: Waypoints },
  { label: "Listing database", href: "/admin/listings", icon: Database },
  { label: "二手商品资料", href: "/admin/secondhand", icon: Database },
  { label: "Workflow runs", href: "/admin/workflows", icon: Activity },
  { label: "Quality & governance", href: "/admin/governance", icon: ShieldCheck },
  { label: "AI models", href: "/admin/models", icon: Cpu },
] as const;

function AdminNav({ mobile = false }: { mobile?: boolean }) {
  const pathname = usePathname();
  return <nav aria-label="Administrator navigation" className={cn("flex gap-1", mobile ? "overflow-x-auto px-4 pb-3" : "flex-col")}>
    {adminNavigation.map(({ label, href, icon: Icon }) => {
      const active = pathname === href || (href !== "/admin" && pathname.startsWith(`${href}/`));
      return <Link key={href} href={href} aria-current={active ? "page" : undefined} className={cn("flex shrink-0 items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2", active ? "bg-sidebar-primary text-sidebar-primary-foreground" : "text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground")}><Icon className="size-4" aria-hidden="true" />{label}</Link>;
    })}
  </nav>;
}

function AdminShell({ children }: { children: React.ReactNode }) {
  return <div className="flex min-h-dvh w-full min-w-0 flex-col bg-muted/20">
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center justify-between border-b bg-card/95 px-4 backdrop-blur sm:px-6">
      <div className="flex items-center gap-3"><span className="grid size-9 place-items-center rounded-xl bg-foreground text-sm font-bold text-background">A</span><span><span className="block text-sm font-semibold leading-tight">Super Agent Admin</span><span className="block text-xs text-muted-foreground">Internal operations</span></span></div>
      <div className="flex items-center gap-2"><AccountMenu /><Link href="/rentals" className="inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium hover:bg-muted focus-visible:outline-2"><ArrowLeft className="size-4" aria-hidden="true" /><span className="hidden sm:inline">Return to user workspace</span><span className="sm:hidden">Rentals</span></Link></div>
    </header>
    <div className="flex w-full min-w-0 flex-1">
      <aside className="sticky top-16 hidden h-[calc(100dvh-4rem)] w-64 shrink-0 border-r bg-sidebar p-4 md:block"><p className="mb-3 px-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Management</p><AdminNav /></aside>
      <main id="main-content" className="min-w-0 flex-1 px-4 py-6 sm:px-6 md:px-8 md:py-8">{children}</main>
    </div>
    <div className="sticky bottom-0 z-20 shrink-0 border-t bg-card/95 pt-3 backdrop-blur md:hidden"><AdminNav mobile /></div>
  </div>;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const auth = useAuth();
  if (pathname.startsWith("/admin")) return <AdminBoundary><AdminShell>{children}</AdminShell></AdminBoundary>;

  return <div className="flex min-h-dvh w-full min-w-0 flex-col bg-background">
    <a href="#main-content" className="fixed left-4 top-2 z-50 -translate-y-20 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground focus:translate-y-0">Skip to content</a>
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center justify-between border-b bg-card/95 px-4 backdrop-blur sm:px-6">
      <Link href="/" className="flex items-center gap-3 rounded-md"><span className="grid size-9 place-items-center rounded-xl bg-primary text-sm font-bold text-primary-foreground">S</span><span><span className="block text-sm font-semibold leading-tight">Super Agent</span><span className="block text-xs text-muted-foreground">Rental workspace</span></span></Link>
      <AccountMenu />
    </header>
    {hasAdminPermission(auth.permissions) && process.env.NEXT_PUBLIC_ACCEPTANCE_ADMIN_URL && <nav aria-label="验收环境导航" className="border-b bg-primary/5 px-4 py-3 sm:px-6">
      <div className="flex w-full min-w-0 flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">验收环境 · 管理后台已单独配置</p>
        <a href={process.env.NEXT_PUBLIC_ACCEPTANCE_ADMIN_URL} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 focus-visible:outline-2 focus-visible:outline-offset-2">
          <Database className="size-4" aria-hidden="true" />数据采集后台<span className="sr-only">（新标签页）</span>
        </a>
      </div>
    </nav>}
    <div className="flex w-full min-w-0 flex-1">
      <aside className="sticky top-16 hidden h-[calc(100dvh-4rem)] w-60 shrink-0 border-r bg-sidebar p-4 md:block"><NavLinks /><AdminLink /></aside>
      <main id="main-content" className="min-w-0 flex-1 px-4 py-6 sm:px-6 md:px-8 md:py-8"><div className="w-full min-w-0">{children}</div></main>
    </div>
    <div className="sticky bottom-0 z-20 shrink-0 border-t bg-card/95 pt-3 backdrop-blur md:hidden"><NavLinks mobile /></div>
  </div>;
}
