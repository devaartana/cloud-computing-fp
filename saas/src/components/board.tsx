"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { CalendarDays, Plus, SlidersHorizontal } from "lucide-react";
import { Button } from "./ui/button";
import { TaskDialog } from "./task-dialog";
import {
  icons,
  labels,
  PriorityLabel,
  displayDate,
  type CardTask,
} from "./labels";
import {
  priorities,
  statuses,
  type Priority,
  type Status,
} from "@/lib/validation";
import { message, request } from "./common";
export function Filters({
  status,
  priority,
}: {
  status?: Status;
  priority?: Priority;
}) {
  const router = useRouter();
  function filter(s?: string, p?: string) {
    const q = new URLSearchParams();
    if (s) q.set("status", s);
    if (p) q.set("priority", p);
    router.replace("/tasks?" + q.toString());
  }
  return (
    <div className="mb-6 flex items-center gap-2">
      <SlidersHorizontal
        size={16}
        className="mr-1 hidden text-muted-foreground sm:block"
      />
      <select
        aria-label="Filter status"
        className="field w-auto"
        value={status ?? ""}
        onChange={(e) => filter(e.target.value, priority)}
      >
        <option value="">All statuses</option>
        {statuses.map((s) => (
          <option key={s} value={s}>
            {labels[s]}
          </option>
        ))}
      </select>
      <select
        aria-label="Filter priority"
        className="field w-auto"
        value={priority ?? ""}
        onChange={(e) => filter(status, e.target.value)}
      >
        <option value="">All priorities</option>
        {priorities.map((p) => (
          <option key={p} value={p}>
            {labels[p]}
          </option>
        ))}
      </select>
    </div>
  );
}
export function Column({
  status,
  priority,
  tasks,
  next,
}: {
  status: Status;
  priority?: Priority;
  tasks: CardTask[];
  next: { before: string; cursor: string } | null;
}) {
  const [cards, setCards] = useState(tasks),
    [more, setMore] = useState(next),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  // Drop previously appended pages when a refresh returns a new first page.
  const [firstPage, setFirstPage] = useState(tasks);
  if (firstPage !== tasks) {
    setFirstPage(tasks);
    setCards(tasks);
    setMore(next);
    setError("");
  }
  const Icon = icons[status];
  async function load() {
    if (!more) return;
    setBusy(true);
    setError("");
    try {
      const q = new URLSearchParams({ ...more, status });
      if (priority) q.set("priority", priority);
      const result = await request("tasks?" + q.toString(), "GET");
      setCards(cards.concat(result.tasks));
      setMore(result.next);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="min-w-0 rounded-xl border bg-sidebar p-3">
      <div className="mb-2 flex items-center gap-2 px-1">
        <Icon size={17} />
        <h2 className="text-sm">{labels[status]}</h2>
        <span className="rounded-md bg-accent px-1.5 py-0.5 text-xs tabular-nums">
          {cards.length}
          {more ? "+" : ""}
        </span>
        <TaskDialog status={status} priority={priority}>
          <Button
            size="icon"
            variant="ghost"
            className="ml-auto"
            aria-label={"New task in " + labels[status]}
          >
            <Plus />
          </Button>
        </TaskDialog>
      </div>
      <div className="grid gap-3">
        {cards.map((t) => (
          <TaskDialog key={t.id} task={t}>
            <button className="panel grid min-w-0 gap-4 p-4 text-left transition-colors hover:border-ring">
              <span className="min-w-0">
                <span className="block wrap-anywhere font-semibold">
                  {t.title}
                </span>
                {t.description && (
                  <span className="mt-1.5 line-clamp-2 wrap-anywhere text-sm text-muted-foreground">
                    {t.description}
                  </span>
                )}
              </span>
              <span className="flex flex-wrap items-center justify-between gap-2">
                <PriorityLabel value={t.priority} />
                {t.dueDate && (
                  <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                    <CalendarDays size={14} />
                    {displayDate(t.dueDate)}
                  </span>
                )}
              </span>
            </button>
          </TaskDialog>
        ))}
        {!cards.length && (
          <TaskDialog status={status} priority={priority}>
            <button className="flex items-center justify-center gap-2 rounded-lg border border-dashed py-8 text-muted-foreground hover:bg-accent">
              <Plus size={16} />
              Add task
            </button>
          </TaskDialog>
        )}
        {more && (
          <Button variant="outline" disabled={busy} onClick={load}>
            {busy ? "Loading…" : "Load more"}
          </Button>
        )}
        {error && (
          <p className="notice" role="alert">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
