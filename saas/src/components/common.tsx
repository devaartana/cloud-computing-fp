"use client";
import { Layers, Sun, Moon } from "lucide-react";
import { useTheme } from "next-themes";
import { Button } from "./ui/button";
export function Brand() {
  return (
    <div className="flex items-center gap-2.5 text-xl font-semibold tracking-tight">
      <span className="grid size-8 place-items-center rounded-lg bg-primary text-primary-foreground">
        <Layers size={20} />
      </span>
      Taskspace
    </div>
  );
}
export function ThemeSwitch() {
  const { theme, setTheme } = useTheme();
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label="Toggle light and dark mode"
      onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
    >
      <Moon className="dark:hidden" />
      <Sun className="hidden dark:block" />
    </Button>
  );
}
export async function request(path: string, method: string, data?: unknown) {
  const res = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    cache: "no-store",
  });
  if (res.status === 401 && !path.startsWith("auth/"))
    location.replace("/login");
  const result = await res.json();
  if (!res.ok) throw new Error(result.error || "Request failed");
  return result;
}
export function message(e: unknown) {
  return e instanceof Error ? e.message : "Please try again.";
}
