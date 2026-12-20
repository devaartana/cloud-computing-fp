"use client";
import { Button } from "@/components/ui/button";
export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <section role="alert" className="panel p-6">
      <h2>Unable to load your workspace</h2>
      <p className="mt-2 mb-5 text-muted-foreground">
        Check your connection and try again.
      </p>
      <Button onClick={() => reset()}>Try again</Button>
    </section>
  );
}
