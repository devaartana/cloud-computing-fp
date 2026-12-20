"use client";
import { useState } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Brand, ThemeSwitch, request, message } from "./common";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
export function AuthForm({ register = false }: { register?: boolean }) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  return (
    <main className="grid min-h-dvh place-items-center bg-sidebar px-4 py-16">
      <div className="absolute top-5 right-5">
        <ThemeSwitch />
      </div>
      <div className="w-full max-w-[410px]">
        <div className="mb-7 flex justify-center">
          <Brand />
        </div>
        <section className="panel p-6 sm:p-8">
          <h1 className="text-2xl">
            {register ? "Create your workspace" : "Welcome back"}
          </h1>
          <p className="mt-1.5 mb-7 text-muted-foreground">
            {register
              ? "Set up a private space for your tasks."
              : "Sign in to your workspace."}
          </p>
          <form
            className="grid gap-5"
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              setError("");
              try {
                await request(
                  register ? "auth/register" : "auth/login",
                  "POST",
                  Object.fromEntries(new FormData(e.currentTarget)),
                );
                location.replace("/dashboard");
              } catch (err) {
                setError(message(err));
                setBusy(false);
              }
            }}
          >
            {register && (
              <>
                <label>
                  Your name
                  <Input
                    name="name"
                    required
                    maxLength={80}
                    autoComplete="name"
                    placeholder="Alex Morgan"
                  />
                </label>
                <label>
                  Workspace name
                  <Input
                    name="workspace"
                    required
                    maxLength={80}
                    placeholder="Studio North"
                  />
                </label>
              </>
            )}
            <label>
              Email
              <Input
                type="email"
                name="email"
                autoComplete="email"
                required
                maxLength={254}
                placeholder="you@example.com"
              />
            </label>
            <label>
              Password
              <Input
                type="password"
                name="password"
                required
                minLength={12}
                maxLength={128}
                autoComplete={register ? "new-password" : "current-password"}
                placeholder={
                  register ? "At least 12 characters" : "Enter your password"
                }
              />
            </label>
            {error && (
              <p role="alert" className="notice">
                {error}
              </p>
            )}
            <Button disabled={busy}>
              {busy
                ? "Please wait…"
                : register
                  ? "Create workspace"
                  : "Sign in"}
              <ArrowRight />
            </Button>
          </form>
        </section>
        <p className="mt-6 text-center text-muted-foreground">
          {register ? "Already have an account?" : "New to Taskspace?"}{" "}
          <Link
            className="font-medium text-foreground underline-offset-4 hover:underline"
            href={register ? "/login" : "/register"}
          >
            {register ? "Sign in" : "Create a workspace"}
          </Link>
        </p>
      </div>
    </main>
  );
}
