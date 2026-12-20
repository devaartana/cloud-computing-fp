import { z } from "zod";
const clean = z
  .string()
  .trim()
  .regex(/^[^\0]*$/);
const name = clean.min(1).max(80);
export const login = z.strictObject({
  email: z.string().trim().toLowerCase().max(254).pipe(z.email()),
  password: z.string().min(12).max(128),
});
export const register = login.extend({ name, workspace: name });
export const statuses = ["TODO", "IN_PROGRESS", "DONE"] as const;
export const priorities = ["LOW", "MEDIUM", "HIGH"] as const;
export type Status = (typeof statuses)[number];
export type Priority = (typeof priorities)[number];
const fields = z.strictObject({
  title: clean.min(1).max(160),
  description: clean.max(4000),
  priority: z.enum(priorities),
  status: z.enum(statuses),
  dueDate: z.iso
    .date()
    .refine((v) => v >= "0001-01-01")
    .nullable(),
});
export const createTask = fields.partial({
  description: true,
  status: true,
  priority: true,
  dueDate: true,
});
export const patchTask = fields
  .partial()
  .refine((data) => Object.keys(data).length > 0);
export const idSchema = z.uuid();
const pagination = {
  limit: z.coerce.number().int().min(1).max(100).default(20),
};
export const filters = z
  .strictObject({
    ...pagination,
    status: fields.shape.status.optional(),
    priority: fields.shape.priority.optional(),
    before: z.iso.datetime({ precision: 3 }).optional(),
    cursor: idSchema.optional(),
  })
  .refine((v) => !!v.before === !!v.cursor);
export const periodSchema = z.string().regex(/^\d{4}-(0[1-9]|1[0-2])$/);
export const usageQuery = z.strictObject({ period: periodSchema.optional() });
export const metricsQuery = usageQuery.extend({
  ...pagination,
  cursor: idSchema.optional(),
});
export function month() {
  return new Date().toISOString().slice(0, 7);
}
