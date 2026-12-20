import { customer, json, body } from "@/lib/http";
import { detail, update, remove } from "@/lib/tasks";
import { patchTask, idSchema } from "@/lib/validation";
type Context = { params: Promise<{ id: string }> };
export function GET(req: Request, { params }: Context) {
  return customer(req, async (user) =>
    json({
      task: await detail(user.tenantId, idSchema.parse((await params).id)),
    }),
  );
}
export function PATCH(req: Request, { params }: Context) {
  return customer(req, async (user, period) =>
    json({
      task: await update(
        user.tenantId,
        period,
        idSchema.parse((await params).id),
        patchTask.parse(await body(req)),
      ),
    }),
  );
}
export function DELETE(req: Request, { params }: Context) {
  return customer(req, async (user) => {
    await remove(user.tenantId, idSchema.parse((await params).id));
    return json({ ok: true });
  });
}
