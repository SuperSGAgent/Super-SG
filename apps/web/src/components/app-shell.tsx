"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Building2, Database, Heart, Home, Menu, Settings } from "lucide-react";
import { cn } from "@/lib/utils";
import { hasAcquisitionPermission } from "@/lib/admin-auth";

const navigation = [
  { label: "Home", href: "/", icon: Home },
  { label: "Rentals", href: "/rentals", icon: Building2 },
  { label: "Saved", href: "/saved", icon: Heart },
  { label: "Settings", href: "/settings", icon: Settings },
] as const;

const adminNavigation = { label: "Data acquisition", href: "/admin/acquisition", icon: Database } as const;

function NavLinks({ mobile = false }: { mobile?: boolean }) {
  const pathname = usePathname();
  return <nav aria-label="Primary navigation" className={cn("flex gap-1", mobile ? "overflow-x-auto px-4 pb-3" : "flex-col")}>
    {[...navigation, ...(hasAcquisitionPermission() ? [adminNavigation] : [])].map(({ label, href, icon: Icon }) => {
      const active = pathname === href;
      return <Link key={href} href={href} aria-current={active ? "page" : undefined} className={cn("flex shrink-0 items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2", active ? "bg-sidebar-primary text-sidebar-primary-foreground" : "text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground")}><Icon className="size-4" aria-hidden="true" />{label}</Link>;
    })}
  </nav>;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return <div className="min-h-dvh min-w-0">
    <a href="#main-content" className="fixed left-4 top-2 z-50 -translate-y-20 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground focus:translate-y-0">Skip to content</a>
    <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b bg-card/95 px-4 backdrop-blur sm:px-6">
      <Link href="/" className="flex items-center gap-3 rounded-md"><span className="grid size-9 place-items-center rounded-xl bg-primary text-sm font-bold text-primary-foreground">S</span><span><span className="block text-sm font-semibold leading-tight">Super Agent</span><span className="block text-xs text-muted-foreground">Rental workspace</span></span></Link>
      <span className="hidden rounded-full border bg-background px-3 py-1 text-xs text-muted-foreground sm:block">UI foundation preview</span>
      <span className="sm:hidden" aria-label="Navigation below"><Menu className="size-5" aria-hidden="true" /></span>
    </header>
    <div className="mx-auto flex max-w-[1600px]">
      <aside className="sticky top-16 hidden h-[calc(100dvh-4rem)] w-60 shrink-0 border-r bg-sidebar p-4 md:block"><NavLinks /><p className="absolute bottom-5 left-5 right-5 text-xs leading-5 text-muted-foreground">Demo surface only<br />No live rental data</p></aside>
      <main id="main-content" className="min-w-0 flex-1 px-4 py-6 sm:px-6 md:px-8 md:py-8"><div className="mx-auto max-w-6xl">{children}</div></main>
    </div>
    <div className="sticky bottom-0 z-20 border-t bg-card/95 pt-3 backdrop-blur md:hidden"><NavLinks mobile /></div>
  </div>;
}
