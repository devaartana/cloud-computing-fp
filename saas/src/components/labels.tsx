import {
  CircleDashed,
  CircleDot,
  CheckCircle2,
  SignalLow,
  SignalMedium,
  SignalHigh,
} from "lucide-react";
import type { Priority, Status } from "@/lib/validation";
export const labels = {
  TODO: "Todo",
  IN_PROGRESS: "In Progress",
  DONE: "Done",
  LOW: "Low",
  MEDIUM: "Medium",
  HIGH: "High",
};
export const icons = {
  TODO: CircleDashed,
  IN_PROGRESS: CircleDot,
  DONE: CheckCircle2,
};
export function PriorityLabel({ value }: { value: Priority }) {
  const Icon = { LOW: SignalLow, MEDIUM: SignalMedium, HIGH: SignalHigh }[
    value
  ];
  return (
    <span
      className={
        "inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium " +
        {
          LOW: "text-muted-foreground border",
          MEDIUM: "bg-accent",
          HIGH: "bg-primary text-primary-foreground",
        }[value]
      }
    >
      <Icon size={15} strokeWidth={2.5} />
      {labels[value]}
    </span>
  );
}
export type CardTask = {
  id: string;
  title: string;
  description: string;
  status: Status;
  priority: Priority;
  dueDate: string | null;
};
export function toCard(
  t: Omit<CardTask, "dueDate"> & { dueDate: Date | null },
): CardTask {
  return { ...t, dueDate: t.dueDate?.toISOString().slice(0, 10) ?? null };
}
export function displayDate(date: string) {
  return new Date(date).toLocaleDateString("en-US", {
    timeZone: "UTC",
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}
