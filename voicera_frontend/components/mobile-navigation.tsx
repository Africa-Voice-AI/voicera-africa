"use client"

import Image from "next/image"
import Link from "next/link"
import { usePathname } from "next/navigation"
import { BarChart3, BookOpen, Bot, History, Menu } from "lucide-react"

import { SidebarTrigger, useSidebar } from "@/components/ui/sidebar"
import { cn } from "@/lib/utils"

const navigationItems = [
  { label: "Agents", href: "/assistants", icon: Bot },
  { label: "Knowledge", href: "/knowledge-base", icon: BookOpen },
  { label: "History", href: "/history", icon: History },
  { label: "Insights", href: "/analytics", icon: BarChart3 },
]

const routeLabels: Record<string, string> = {
  assistants: "Voice agents",
  "knowledge-base": "Knowledge base",
  history: "Call history",
  analytics: "Analytics",
  campaigns: "Campaigns",
  audiences: "Audiences",
  numbers: "Phone numbers",
  members: "Team members",
  integrations: "Integrations",
  meetings: "Conversation details",
}

function matchesRoute(pathname: string, href: string) {
  return pathname === href || pathname.startsWith(`${href}/`)
}

export function MobileTopbar() {
  const pathname = usePathname()
  const routeSegment = pathname.split("/")[1]

  return (
    <div className="flex shrink-0 items-center justify-between border-b border-slate-200/80 bg-white/95 px-4 pb-2 pt-[max(0.5rem,env(safe-area-inset-top))] backdrop-blur-md md:hidden">
      <Link
        href="/assistants"
        className="flex min-h-11 min-w-0 items-center gap-3 rounded-xl"
        aria-label="Go to your voice agents"
      >
        <Image src="/voicera.svg" alt="" width={32} height={32} className="size-8 shrink-0" />
        <span className="min-w-0">
          <span className="block text-sm font-semibold leading-5 text-slate-900">VoicERA</span>
          <span className="block truncate text-xs leading-4 text-slate-500">
            {routeLabels[routeSegment] || "Dashboard"}
          </span>
        </span>
      </Link>
      <SidebarTrigger
        className="size-11 rounded-xl border border-slate-200 bg-white text-slate-700"
        aria-label="Open navigation menu"
      />
    </div>
  )
}

export function MobileNavigation() {
  const pathname = usePathname()
  const { setOpenMobile } = useSidebar()
  const moreIsActive = !navigationItems.some((item) => matchesRoute(pathname, item.href))

  return (
    <nav
      aria-label="Mobile navigation"
      className="z-20 shrink-0 border-t border-slate-200/80 bg-white/95 px-2 pb-[env(safe-area-inset-bottom)] backdrop-blur-md md:hidden"
    >
      <div className="grid h-16 grid-cols-5 gap-1">
        {navigationItems.map((item) => {
          const isActive = matchesRoute(pathname, item.href)

          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={isActive ? "page" : undefined}
              className={cn(
                "flex min-w-0 flex-col items-center justify-center gap-1 rounded-xl text-[11px] font-medium transition-colors",
                isActive ? "text-emerald-700" : "text-slate-500 hover:text-slate-900"
              )}
            >
              <item.icon className={cn("size-5", isActive && "stroke-[2.25]")} />
              <span className="max-w-full truncate">{item.label}</span>
            </Link>
          )
        })}
        <button
          type="button"
          onClick={() => setOpenMobile(true)}
          aria-label="Show all navigation options"
          className={cn(
            "flex flex-col items-center justify-center gap-1 rounded-xl text-[11px] font-medium transition-colors",
            moreIsActive ? "text-emerald-700" : "text-slate-500 hover:text-slate-900"
          )}
        >
          <Menu className={cn("size-5", moreIsActive && "stroke-[2.25]")} />
          <span>More</span>
        </button>
      </div>
    </nav>
  )
}
