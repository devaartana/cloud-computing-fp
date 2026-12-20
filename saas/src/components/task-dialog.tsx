"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Plus, Trash2 } from "lucide-react";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Modal, Trigger, Content, Close } from "./ui/dialog";
import { message, request } from "./common";
import { labels, type CardTask } from "./labels";
import {
  priorities,
  statuses,
  type Status,
  type Priority,
} from "@/lib/validation";
export function TaskDialog({
  task,
  status = "TODO",
  priority = "MEDIUM",
  children,
}: {
  task?: CardTask;
  status?: Status;
  priority?: Priority;
  children?: React.ReactNode;
}) {
  const [open, setOpen] = useState(false),
    [deleting, setDeleting] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const router = useRouter();
  function change(value: boolean) {
    if (busy) return;
    setOpen(value);
    setError("");
    setDeleting(false);
  }
  async function submit(values?: FormData) {
    setBusy(true);
    setError("");
    const data = values ? Object.fromEntries(values) : undefined;
    try {
      await request(
        task ? "tasks/" + task.id : "tasks",
        deleting ? "DELETE" : task ? "PATCH" : "POST",
        data && { ...data, dueDate: data.dueDate || null },
      );
      setOpen(false);
      router.refresh();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal open={open} onOpenChange={change}>
      <Trigger asChild>
        {children ?? (
          <Button>
            <Plus />
            New task
          </Button>
        )}
      </Trigger>
      <Content
        title={deleting ? "Delete task?" : task ? "Task details" : "New task"}
        description={
          deleting
            ? "This action cannot be undone."
            : task
              ? "Review or update this task."
              : "Add a task to your workspace."
        }
      >
        <form
          className={deleting ? "hidden" : "grid gap-4"}
          onSubmit={(e) => {
            e.preventDefault();
            submit(new FormData(e.currentTarget));
          }}
        >
          <label>
            Title
            <Input
              name="title"
              required
              pattern={".*\\S.*"}
              maxLength={160}
              defaultValue={task?.title}
              placeholder="What needs to be done?"
            />
          </label>
          <label>
            Description
            <textarea
              className="field h-24 py-2"
              name="description"
              maxLength={4000}
              defaultValue={task?.description}
              placeholder="Add details (optional)"
            />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label>
              Status
              <select
                className="field"
                name="status"
                defaultValue={task?.status ?? status}
              >
                {statuses.map((s) => (
                  <option key={s} value={s}>
                    {labels[s]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Priority
              <select
                className="field"
                name="priority"
                defaultValue={task?.priority ?? priority}
              >
                {priorities.map((s) => (
                  <option key={s} value={s}>
                    {labels[s]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label>
            Due date (optional)
            <Input
              type="date"
              min="0001-01-01"
              max="9999-12-31"
              name="dueDate"
              defaultValue={task?.dueDate?.slice(0, 10)}
            />
          </label>
          <div className="mt-2 flex justify-end gap-2">
            {task && (
              <Button
                type="button"
                className="mr-auto"
                variant="ghost"
                size="icon"
                aria-label="Delete task"
                onClick={() => {
                  setError("");
                  setDeleting(true);
                }}
                disabled={busy}
              >
                <Trash2 />
              </Button>
            )}
            <Close asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </Close>
            <Button disabled={busy}>
              {busy ? "Saving…" : task ? "Save changes" : "Create task"}
            </Button>
          </div>
        </form>
        {deleting && (
          <>
            <p className="mb-6 wrap-anywhere font-medium">{task?.title}</p>
            <div className="flex justify-end gap-2">
              <Button
                variant="outline"
                onClick={() => setDeleting(false)}
                disabled={busy}
              >
                Cancel
              </Button>
              <Button disabled={busy} onClick={() => submit()}>
                Delete task
              </Button>
            </div>
          </>
        )}
        {error && (
          <p role="alert" className="notice mt-3">
            {error}
          </p>
        )}
      </Content>
    </Modal>
  );
}
