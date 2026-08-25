"use client"

import dynamic from "next/dynamic"
import { SidebarProvider, SidebarInset } from "@/components/ui/sidebar"
import { MobileNavigation, MobileTopbar } from "@/components/mobile-navigation"

// Dynamic import with SSR disabled to prevent hydration mismatch with Radix UI IDs
const AppSidebar = dynamic(
  () => import("@/components/app-sidebar").then((mod) => mod.AppSidebar),
  { ssr: false }
)

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <SidebarProvider className="h-dvh min-h-0 overflow-hidden">
      <AppSidebar />
      <SidebarInset className="h-dvh min-h-0 min-w-0 overflow-hidden">
        <MobileTopbar />
        <div className="min-h-0 min-w-0 flex-1 overflow-hidden">{children}</div>
        <MobileNavigation />
      </SidebarInset>
    </SidebarProvider>
  )
}
