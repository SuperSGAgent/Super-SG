"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowLeft, Bot, Database, Heart, Home, Menu, Search, Settings, Upload } from "lucide-react";
import { cn } from "@/lib/utils";
import { hasAcquisitionPermission } from "@/lib/admin-auth";

const navigation = [
  { label: "Home", href: "/", icon: Home },
  { label: "Super concierge", href: "/rentals", icon: Bot },
  { label: "Browse listings", href: "/rentals/browse", icon: Search },
  { label: "List a property", href: "/rentals/list-property", icon: Upload },
  { label: "Saved", href: "/saved", icon: Heart },
  { label: "Settings", href: "/settings", icon: Settings },
] as const;

function NavLinks({ mobile = false }: { mobile?: boolean }) {
  const pathname = usePathname();
  return <nav aria-label="Primary navigation" className={cn("flex gap-1", mobile ? "overflow-x-auto px-4 pb-3" : "flex-col")}>
    {navigation.map(({ label, href, icon: Icon }) => {
      const active = pathname === href || (href !== "/rentals" && href !== "/" && pathname.startsWith(`${href}/`));
      return <Link key={href} href={href} aria-current={active ? "page" : undefined} className={cn("flex shrink-0 items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2", active ? "bg-sidebar-primary text-sidebar-primary-foreground" : "text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground")}><Icon className="size-4" aria-hidden="true" />{label}</Link>;
    })}
  </nav>;
}

function AdminLink() {
  if (!hasAcquisitionPermission()) return null;
  return <div className="mt-5 border-t pt-5">
    <p className="mb-2 px-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Administrator</p>
    <Link href="/admin/acquisition" className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-sidebar-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-2"><Database className="size-4" aria-hidden="true" />Acquisition console</Link>
  </div>;
}

function AdminShell({ children }: { children: React.ReactNode }) {
  return <div className="min-h-dvh bg-muted/20">
    <header className="flex h-16 items-center justify-between border-b bg-card px-4 sm:px-6">
      <div className="flex items-center gap-3"><span className="grid size-9 place-items-center rounded-xl bg-foreground text-sm font-bold text-background">A</span><span><span className="block text-sm font-semibold leading-tight">Super Agent Admin</span><span className="block text-xs text-muted-foreground">Internal operations</span></span></div>
      <Link href="/" className="inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium hover:bg-muted focus-visible:outline-2"><ArrowLeft className="size-4" aria-hidden="true" />Return to user workspace</Link>
    </header>
    <main id="main-content" className="px-4 py-6 sm:px-6 md:px-8 md:py-8">{children}</main>
  </div>;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  if (pathname.startsWith("/admin")) return <AdminShell>{children}</AdminShell>;

  return <div className="min-h-dvh min-w-0">
    <a href="#main-content" className="fixed left-4 top-2 z-50 -translate-y-20 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground focus:translate-y-0">Skip to content</a>
    <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b bg-card/95 px-4 backdrop-blur sm:px-6">
      <Link href="/" className="flex items-center gap-3 rounded-md"><span className="grid size-9 place-items-center rounded-xl bg-primary text-sm font-bold text-primary-foreground">S</span><span><span className="block text-sm font-semibold leading-tight">Super Agent</span><span className="block text-xs text-muted-foreground">Rental workspace</span></span></Link>
      <span className="hidden rounded-full border bg-background px-3 py-1 text-xs text-muted-foreground sm:block">Rental workspace</span>
      <span className="sm:hidden" aria-label="Navigation below"><Menu className="size-5" aria-hidden="true" /></span>
    </header>
    <div className="mx-auto flex max-w-[1600px]">
      <aside className="sticky top-16 hidden h-[calc(100dvh-4rem)] w-60 shrink-0 border-r bg-sidebar p-4 md:block"><NavLinks /><AdminLink /></aside>
      <main id="main-content" className="min-w-0 flex-1 px-4 py-6 sm:px-6 md:px-8 md:py-8"><div className="mx-auto max-w-6xl">{children}</div></main>
    </div>
    <div className="sticky bottom-0 z-20 border-t bg-card/95 pt-3 backdrop-blur md:hidden"><NavLinks mobile /></div>
  </div>;
}
