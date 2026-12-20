import { db } from "./db";
import { json, handle, body, HttpError } from "./http";
import { settings, hashPassword, verifyPassword, ttl, issue } from "./security";
import { login, register } from "./validation";
export function auth(req: Request, action: "register" | "login" | "logout") {
  return handle(req, async () => {
    const { cookie, secure } = settings();
    let token = "";
    if (action === "register") {
      const { name, email, password, workspace } = register.parse(
        await body(req),
      );
      const passwordHash = await hashPassword(password);
      const user = await db().$transaction(async (tx) => {
        const tenant = await tx.tenant.create({ data: { name: workspace } });
        return tx.user.create({
          data: { tenantId: tenant.id, name, email, passwordHash },
        });
      });
      token = await issue(user);
    } else if (action === "login") {
      const { email, password } = login.parse(await body(req));
      const user = await db().user.findUnique({ where: { email } });
      if (!(await verifyPassword(password, user?.passwordHash)) || !user)
        throw new HttpError(401, "Incorrect email or password");
      token = await issue(user);
    }
    const response = json({ ok: true }, action === "register" ? 201 : 200);
    response.cookies.set(cookie, token, {
      httpOnly: true,
      secure,
      sameSite: "lax",
      path: "/",
      maxAge: token ? ttl : 0,
    });
    return response;
  });
}
