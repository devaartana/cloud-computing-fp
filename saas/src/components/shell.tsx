"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as Menu from "@radix-ui/react-dropdown-menu";
import { useState } from "react";
import {
  LayoutDashboard,
  Columns3,
  ChartNoAxesCombined,
  PanelLeft,
  ChevronsUpDown,
  LogOut,
  Building2,
  ChevronRight,
} from "lucide-react";
import { Button } from "./ui/button";
import { Modal, Trigger, Content } from "./ui/dialog";
import { Brand, ThemeSwitch, request } from "./common";
const routes = [
  ["Dashboard", "/dashboard", LayoutDashboard],
  ["Tasks", "/tasks", Columns3],
  ["Usage", "/usage", ChartNoAxesCombined],
] as const;
export function Shell({
  children,
  name,
  email,
  workspace,
}: {
  children: React.ReactNode;
  name: string;
  email: string;
  workspace: string;
}) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(false);
  const sidebar = (
    <div className="flex h-full flex-col overflow-auto px-4 py-5">
      <div className="px-2">
        <Brand />
      </div>
      <div className="mt-10 mb-3 px-3 eyebrow">Workspace</div>
      <nav className="grid gap-1">
        {routes.map(([label, href, Icon]) => (
          <Link
            key={href}
            href={href}
            onClick={() => setOpen(false)}
            aria-current={path === href ? "page" : undefined}
            className="flex items-center gap-3 rounded-lg px-3 py-2.5 font-medium text-muted-foreground hover:bg-muted aria-[current]:bg-accent aria-[current]:text-foreground"
          >
            <Icon size={17} />
            {label}
          </Link>
        ))}
      </nav>
      <div className="mt-auto border-t pt-3">
        {error && <p role="alert">Sign out failed. Please retry.</p>}
        <Menu.Root>
          <Menu.Trigger className="flex w-full items-center gap-2.5 rounded-lg p-2 text-left hover:bg-accent">
            <span className="grid size-9 shrink-0 place-items-center rounded-full bg-primary font-medium text-primary-foreground">
              {name.slice(0, 1).toUpperCase()}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium">{name}</span>
              <span className="block truncate eyebrow">{email}</span>
            </span>
            <ChevronsUpDown size={15} />
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Content
              side="top"
              sideOffset={6}
              className="panel z-[60] w-52 p-1 shadow-md"
            >
              <Menu.Label className="truncate p-2 eyebrow">
                {workspace}
              </Menu.Label>
              <Menu.Item
                className="flex cursor-pointer items-center gap-2 rounded-md p-2 outline-none focus:bg-accent"
                onSelect={async () => {
                  try {
                    await request("auth/logout", "POST");
                    location.replace("/login");
                  } catch {
                    setError(true);
                  }
                }}
              >
                <LogOut size={16} />
                Sign out
              </Menu.Item>
            </Menu.Content>
          </Menu.Portal>
        </Menu.Root>
      </div>
    </div>
  );
  return (
    <div className="min-h-dvh lg:pl-60">
      <aside className="fixed inset-y-0 left-0 hidden w-60 border-r bg-sidebar lg:block">
        {sidebar}
      </aside>
      <header className="flex h-[72px] items-center gap-3 border-b px-4 sm:px-8">
        <Modal open={open} onOpenChange={setOpen}>
          <Trigger asChild>
            <Button
              className="lg:hidden"
              variant="ghost"
              size="icon"
              aria-label="Open navigation"
            >
              <PanelLeft />
            </Button>
          </Trigger>
          <Content
            title="Navigation"
            description="Workspace links and account"
            drawer
          >
            {sidebar}
          </Content>
        </Modal>
        <Building2 size={16} className="text-muted-foreground" />
        <span className="truncate text-muted-foreground">{workspace}</span>
        <ChevronRight size={14} className="text-muted-foreground" />
        <span className="font-medium">
          {routes.find((r) => r[1] === path)?.[0]}
        </span>
        <div className="ml-auto">
          <ThemeSwitch />
        </div>
      </header>
      <main className="mx-auto max-w-[1440px] px-4 py-8 sm:px-8 lg:py-10 xl:px-12">
        {children}
      </main>
    </div>
  );
}
