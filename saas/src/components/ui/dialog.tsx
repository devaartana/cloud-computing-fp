"use client";
import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./button";
export const Modal = Dialog.Root;
export const Trigger = Dialog.Trigger;
export const Close = Dialog.Close;
export function Content({
  title,
  description,
  children,
  drawer = false,
}: {
  title: string;
  description: string;
  children: ReactNode;
  drawer?: boolean;
}) {
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-40 bg-black/40" />
      <Dialog.Content
        className={
          drawer
            ? "fixed inset-y-0 left-0 z-50 w-72 max-w-full bg-sidebar"
            : "fixed left-1/2 top-1/2 z-50 max-h-[92dvh] w-[min(30rem,94vw)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-2xl border bg-card p-6 shadow-lg"
        }
      >
        <Dialog.Title
          className={
            drawer ? "sr-only" : "pr-8 text-xl font-semibold tracking-tight"
          }
        >
          {title}
        </Dialog.Title>
        <Dialog.Description
          className={
            drawer ? "sr-only" : "mt-1 mb-5 text-sm text-muted-foreground"
          }
        >
          {description}
        </Dialog.Description>
        {children}
        <Dialog.Close asChild>
          <Button
            variant="ghost"
            size="icon"
            className="absolute top-4 right-4"
            aria-label="Close"
          >
            <X />
          </Button>
        </Dialog.Close>
      </Dialog.Content>
    </Dialog.Portal>
  );
}
