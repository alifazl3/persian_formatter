import { Router } from "express";
import { ShareHandler } from "./handlers/shareHandler";
import { ReportHandler } from "./handlers/reportHandler";

/** Wires the share + report endpoints onto an /api router. */
export function createApiRouter(
  shareHandler: ShareHandler,
  reportHandler: ReportHandler
): Router {
  const router = Router();

  router.post("/shares", shareHandler.create);
  router.get("/shares", shareHandler.list);
  router.delete("/shares", shareHandler.removeMany);
  router.get("/shares/:id", shareHandler.get);
  router.patch("/shares/:id", shareHandler.update);
  router.delete("/shares/:id", shareHandler.remove);

  router.post("/shares/:id/reports", reportHandler.create);
  router.get("/reports", reportHandler.list);

  return router;
}
